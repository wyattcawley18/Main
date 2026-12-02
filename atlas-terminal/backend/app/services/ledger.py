"""PORT ledger: transactions are the source of truth; lots, cash, realized/unrealized P&L, income and performance are
derived by replaying them in date order. Nothing here is estimated: missing prices or dates are reported, not filled.

Transaction types: buy, sell, dividend (cash), reinvest (dividend reinvested: amount + qty/price), split (qty = ratio,
e.g. 4 for 4-for-1), deposit, withdrawal, fee. Sells use FIFO lots unless specific lots are chosen.
Cash is tracked only if the portfolio has deposits/withdrawals; otherwise buys count as money put in and sales/dividends
as money taken out (for time- and money-weighted returns)."""
from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

from ..core.db import get_db
from ..core.models import DataUnavailable

TYPES = ("buy", "sell", "dividend", "reinvest", "split", "deposit", "withdrawal", "fee")
LONG_TERM_DAYS = 365


class LedgerError(ValueError):
    pass


# ================================================================== replay (pure)
@dataclass
class Book:
    cash: float = 0.0
    tracked: bool = False
    lots: dict[str, list[dict]] = field(default_factory=dict)
    realized: list[dict] = field(default_factory=list)
    income: list[dict] = field(default_factory=list)
    flows: list[tuple[str, float]] = field(default_factory=list)   # external flows, + = money in (investor → portfolio)
    errors: list[dict] = field(default_factory=list)
    fees: float = 0.0

    def qty(self, symbol: str) -> float:
        return sum(l["qty"] for l in self.lots.get(symbol, []))


def holding_term(acquired: str, sold: str, date_unknown: bool = False) -> str:
    if date_unknown:
        return "unknown"
    return "long" if (date.fromisoformat(sold) - date.fromisoformat(acquired)).days > LONG_TERM_DAYS else "short"


def apply_tx(b: Book, t: dict) -> None:
    typ, sym, d = t["type"], t.get("symbol"), t["date"]
    qty, price = float(t.get("qty") or 0), float(t.get("price") or 0)
    amount, fees = float(t.get("amount") or 0), float(t.get("fees") or 0)
    meta = t.get("meta") or {}
    b.fees += fees if typ != "fee" else amount
    if typ == "deposit":
        b.cash += amount
        b.flows.append((d, amount))
    elif typ == "withdrawal":
        b.cash -= amount
        b.flows.append((d, -amount))
    elif typ == "fee":
        b.cash -= amount
        if not b.tracked:
            b.flows.append((d, amount))          # paid from outside: money in that buys nothing
    elif typ in ("buy", "reinvest"):
        cost = qty * price + fees
        if typ == "reinvest":
            b.income.append({"date": d, "symbol": sym, "amount": amount or qty * price, "kind": "dividend (reinvested)", "tx": t["id"]})
            b.cash += (amount or qty * price) - cost
            if not b.tracked:
                b.flows.append((d, cost - (amount or qty * price)))
        else:
            b.cash -= cost
            if not b.tracked:
                b.flows.append((d, cost))
        b.lots.setdefault(sym, []).append({"lot_id": t["id"], "symbol": sym, "date": d, "qty": qty, "orig_qty": qty,
                                           "cps": cost / qty if qty else 0.0, "date_unknown": bool(meta.get("date_unknown"))})
    elif typ == "sell":
        lots = b.lots.get(sym, [])
        held = sum(l["qty"] for l in lots)
        if qty > held + 1e-9:
            b.errors.append({"tx": t["id"], "date": d, "error": f"sell of {qty:g} {sym} exceeds the {held:g} shares held on {d} — "
                                                               f"only {held:g} applied (record the missing buys)"})
            qty = held
        if qty <= 0:
            return
        net_px = price - fees / qty if qty else price
        chosen = t.get("lots") or []
        order: list[tuple[dict, float]] = []
        if chosen:
            want = {int(c["lot_id"]): float(c["qty"]) for c in chosen}
            if abs(sum(want.values()) - qty) > 1e-6:
                b.errors.append({"tx": t["id"], "date": d, "error": "chosen lot quantities don't add up to the sell quantity — FIFO used"})
                want = {}
            for l in lots:
                if l["lot_id"] in want:
                    if want[l["lot_id"]] > l["qty"] + 1e-9:
                        b.errors.append({"tx": t["id"], "date": d, "error": f"lot {l['lot_id']} has only {l['qty']:g} shares — FIFO used"})
                        order = []
                        break
                    order.append((l, want[l["lot_id"]]))
            if want and sum(q for _, q in order) < qty - 1e-9:
                order = []
        if not order:
            left = qty
            for l in lots:
                if left <= 1e-12:
                    break
                take = min(l["qty"], left)
                order.append((l, take))
                left -= take
        for l, q in order:
            l["qty"] -= q
            b.realized.append({"date": d, "symbol": sym, "qty": q, "proceeds": q * net_px, "cost": q * l["cps"], "gain": q * (net_px - l["cps"]),
                               "acquired": l["date"], "lot_id": l["lot_id"], "term": holding_term(l["date"], d, l["date_unknown"]), "tx": t["id"]})
        b.lots[sym] = [l for l in lots if l["qty"] > 1e-9]
        b.cash += qty * price - fees
        if not b.tracked:
            b.flows.append((d, -(qty * price - fees)))
    elif typ == "dividend":
        b.cash += amount
        b.income.append({"date": d, "symbol": sym, "amount": amount, "kind": "dividend (cash)", "tx": t["id"]})
        if not b.tracked:
            b.flows.append((d, -amount))
    elif typ == "split":
        r = qty
        if r <= 0:
            b.errors.append({"tx": t["id"], "date": d, "error": "split ratio must be > 0"})
            return
        for l in b.lots.get(sym, []):
            l["qty"] *= r
            l["orig_qty"] *= r
            l["cps"] /= r


def replay(txs: list[dict], upto: str | None = None) -> Book:
    b = Book(tracked=any(t["type"] in ("deposit", "withdrawal") for t in txs))
    for t in sorted(txs, key=lambda t: (t["date"], 0 if t["type"] in ("deposit", "split") else 1, t["id"])):
        if upto and t["date"] > upto:
            break
        apply_tx(b, t)
    return b


def validate(t: dict) -> dict:
    typ = str(t.get("type", "")).lower()
    if typ not in TYPES:
        raise LedgerError(f"type must be one of {', '.join(TYPES)}")
    try:
        d = date.fromisoformat(str(t.get("date", ""))[:10]).isoformat()
    except ValueError:
        raise LedgerError("date must be YYYY-MM-DD")
    if d > date.today().isoformat():
        raise LedgerError("date is in the future")
    sym = (str(t.get("symbol") or "").upper().strip()) or None
    qty = float(t.get("qty") or 0)
    price = float(t.get("price") or 0)
    amount = float(t.get("amount") or 0)
    fees = float(t.get("fees") or 0)
    if fees < 0:
        raise LedgerError("fees must be ≥ 0")
    if typ in ("buy", "sell", "reinvest", "dividend", "split") and not sym:
        raise LedgerError(f"a {typ} needs a symbol")
    if typ in ("buy", "sell", "reinvest") and (qty <= 0 or price <= 0):
        raise LedgerError(f"a {typ} needs quantity > 0 and price > 0")
    if typ in ("dividend", "deposit", "withdrawal", "fee") and amount <= 0:
        raise LedgerError(f"a {typ} needs an amount > 0")
    if typ == "split" and qty <= 0:
        raise LedgerError("a split needs a ratio > 0 (e.g. 4 for 4-for-1, 0.1 for 1-for-10)")
    lots = t.get("lots") or None
    if lots and typ != "sell":
        raise LedgerError("lots can only be chosen on a sell")
    return {"type": typ, "date": d, "symbol": sym, "qty": qty or None, "price": price or None, "amount": amount or None, "fees": fees,
            "lots": lots, "note": (str(t.get("note") or "")[:200]) or None, "meta": t.get("meta") or {}}


# ================================================================== performance math (pure)
def twr_series(days: list[str], values: list[float | None], flows_by_day: dict[str, float]) -> list[tuple[str, float]]:
    """Cumulative time-weighted return index (start 100). Flows are assumed at the START of their day:
    r_t = V_t / (V_{t−1} + F_t) − 1. Days without a valuation are skipped (never filled in)."""
    out, idx, prev = [], 100.0, 0.0
    started = False
    pending_flow = 0.0
    for d, v in zip(days, values):
        f = flows_by_day.get(d, 0.0) + pending_flow
        if v is None:
            pending_flow = f
            continue
        pending_flow = 0.0
        base = prev + f
        if not started:
            if base > 0:
                started = True
                idx *= v / base
                out.append((d, idx))
        elif base > 1e-9:
            idx *= v / base
            out.append((d, idx))
        prev = v
    return out


def xirr(cashflows: list[tuple[str, float]]) -> float | None:
    """Annual money-weighted return. cashflows from the investor's view: money in = negative, money out/terminal value = positive."""
    cfs = [(date.fromisoformat(d), a) for d, a in cashflows if a]
    if len(cfs) < 2 or not (any(a < 0 for _, a in cfs) and any(a > 0 for _, a in cfs)):
        return None
    d0 = min(d for d, _ in cfs)

    def npv(r):
        return sum(a / (1 + r) ** ((d - d0).days / 365.0) for d, a in cfs)
    lo, hi = -0.9999, 1.0
    while npv(hi) > 0 and hi < 1e6:
        hi *= 2
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def raw_close(adj_close: float, d: str, splits: list[dict]) -> float:
    """Undo later splits on a split-adjusted close so it matches share counts as they were on date d."""
    f = 1.0
    for s in splits:
        if s["date"] > d and s.get("ratio"):
            f *= s["ratio"]
    return adj_close * f


# ================================================================== storage
async def txs(portfolio: str) -> list[dict]:
    rows = await get_db().fetchall("SELECT * FROM ledger_tx WHERE portfolio=? ORDER BY date, id", (portfolio,))
    for r in rows:
        r["lots"] = json.loads(r["lots"]) if r["lots"] else None
        r["meta"] = json.loads(r["meta"]) if r["meta"] else {}
    return rows


async def portfolios() -> list[str]:
    rows = await get_db().fetchall("SELECT DISTINCT portfolio FROM ledger_tx UNION SELECT DISTINCT portfolio FROM positions ORDER BY 1")
    return [r["portfolio"] for r in rows] or ["Main"]


async def sync_positions(portfolio: str) -> None:
    """Keep the `positions` table (used by PORT summary, risk, ETF look-through, INSD scopes, BRIEF) equal to the open lots."""
    b = replay(await txs(portfolio))
    db = get_db()
    async with db.tx() as c:
        await c.execute("DELETE FROM positions WHERE portfolio=?", (portfolio,))
        for sym, lots in b.lots.items():
            for l in lots:
                await c.execute("INSERT INTO positions(portfolio, symbol, qty, cost, opened) VALUES(?,?,?,?,?)",
                                (portfolio, sym, l["qty"], l["cps"], None if l["date_unknown"] else l["date"]))


async def add_tx(portfolio: str, t: dict, source: str = "manual", ext_id: str | None = None) -> int:
    v = validate(t)
    portfolio = (portfolio or "Main").strip()[:40] or "Main"
    tid = await get_db().execute(
        "INSERT INTO ledger_tx(portfolio, date, type, symbol, qty, price, amount, fees, lots, note, source, ext_id, meta) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (portfolio, v["date"], v["type"], v["symbol"], v["qty"], v["price"], v["amount"], v["fees"], json.dumps(v["lots"]) if v["lots"] else None,
         v["note"], source, ext_id, json.dumps(v["meta"]) if v["meta"] else None))
    await sync_positions(portfolio)
    return tid


async def update_tx(tid: int, t: dict) -> None:
    row = await get_db().fetchone("SELECT * FROM ledger_tx WHERE id=?", (tid,))
    if not row:
        raise LedgerError("unknown transaction")
    merged = {**row, "lots": json.loads(row["lots"]) if row["lots"] else None, "meta": json.loads(row["meta"]) if row["meta"] else {}, **t}
    v = validate(merged)
    meta = dict(merged.get("meta") or {})
    if "date" in t and t["date"] != row["date"] and meta.get("date_unknown"):
        meta["date_unknown"] = False          # the user supplied the real purchase date
    await get_db().execute("UPDATE ledger_tx SET date=?, type=?, symbol=?, qty=?, price=?, amount=?, fees=?, lots=?, note=?, meta=? WHERE id=?",
                           (v["date"], v["type"], v["symbol"], v["qty"], v["price"], v["amount"], v["fees"],
                            json.dumps(v["lots"]) if v["lots"] else None, v["note"], json.dumps(meta) if meta else None, tid))
    await sync_positions(row["portfolio"])


async def delete_tx(tid: int) -> None:
    row = await get_db().fetchone("SELECT portfolio FROM ledger_tx WHERE id=?", (tid,))
    if not row:
        raise LedgerError("unknown transaction")
    await get_db().execute("DELETE FROM ledger_tx WHERE id=?", (tid,))
    await sync_positions(row["portfolio"])


async def migrate_positions() -> None:
    """One-time: the earlier PORT stored positions directly; turn each into an opening buy so nothing is lost."""
    db = get_db()
    if await db.kv_get("migr:ledger_v1"):
        return
    rows = await db.fetchall("SELECT * FROM positions ORDER BY id")
    have = await db.fetchone("SELECT COUNT(*) AS n FROM ledger_tx")
    if rows and not have["n"]:
        today = date.today().isoformat()
        for r in rows:
            if r["qty"] <= 0 or r["cost"] <= 0:
                continue
            known = bool(r["opened"])
            await db.execute(
                "INSERT INTO ledger_tx(portfolio, date, type, symbol, qty, price, amount, fees, note, source, meta) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (r["portfolio"], (r["opened"] or today)[:10], "buy", r["symbol"], r["qty"], r["cost"], None, 0.0,
                 "opening position from the earlier PORT list" + ("" if known else " — purchase date unknown"), "migration",
                 json.dumps({"date_unknown": not known})))
    await db.kv_set("migr:ledger_v1", True)


# ================================================================== views
async def book(portfolio: str) -> dict:
    from .quotes import batch_quotes
    t = await txs(portfolio)
    b = replay(t)
    syms = sorted(s for s, ls in b.lots.items() if ls)
    quotes = await batch_quotes(syms) if syms else {}
    today = date.today().isoformat()
    lots, unreal = [], {"short": 0.0, "long": 0.0, "unknown": 0.0}
    mv_total = 0.0
    unpriced = []
    for s in syms:
        q = quotes.get(s) or {}
        last = (q.get("data") or {}).get("last")
        if last is None:
            unpriced.append(s)
        for l in b.lots[s]:
            term = holding_term(l["date"], today, l["date_unknown"])
            mv = l["qty"] * last if last is not None else None
            ug = (last - l["cps"]) * l["qty"] if last is not None else None
            if ug is not None:
                unreal[term] += ug
                mv_total += mv
            lots.append({**l, "last": last, "quote_meta": q.get("meta"), "market_value": mv, "unrealized": ug, "term": term,
                         "days_held": None if l["date_unknown"] else (date.today() - date.fromisoformat(l["date"])).days,
                         "long_term_on": None if l["date_unknown"] else (date.fromisoformat(l["date"]) + timedelta(days=LONG_TERM_DAYS + 1)).isoformat()})
    rz = {"short": sum(r["gain"] for r in b.realized if r["term"] == "short"), "long": sum(r["gain"] for r in b.realized if r["term"] == "long"),
          "unknown": sum(r["gain"] for r in b.realized if r["term"] == "unknown")}
    year = str(date.today().year)
    return {"portfolio": portfolio, "portfolios": await portfolios(), "transactions": t, "lots": lots, "realized": b.realized,
            "income": b.income, "errors": b.errors, "cash": b.cash if b.tracked else None, "cash_tracked": b.tracked,
            "market_value": mv_total if not unpriced else None, "unpriced": unpriced,
            "totals": {"unrealized": unreal, "realized": rz, "realized_ytd": sum(r["gain"] for r in b.realized if r["date"].startswith(year)),
                       "income_total": sum(i["amount"] for i in b.income), "income_ytd": sum(i["amount"] for i in b.income if i["date"].startswith(year)),
                       "fees_total": b.fees},
            "notes": ["Lots: FIFO unless you choose specific lots on a sell. Cost basis includes buy fees; proceeds are net of sell fees.",
                      f"Long-term = held more than {LONG_TERM_DAYS} days (US rule of thumb; not tax advice).",
                      "Cash is tracked once you record deposits/withdrawals; otherwise buys count as money in and sales/dividends as money out."]}


async def dividend_history(symbol: str) -> list[dict]:
    """Full ex-date history from Yahoo, with pay dates from FMP where it has them (free plan: latest 5)."""
    from ..core.cache import TTL, fetch
    from ..providers.registry import P

    async def safe(key, fn, what):
        try:
            return (await fetch(key, TTL["fundamentals"], [fn], what)).data
        except DataUnavailable:
            return []
    yh, fm = await asyncio.gather(safe(f"div:{symbol}", ("Yahoo (yfinance)", lambda: P.yahoo.dividends(symbol)), f"dividends {symbol}"),
                                  safe(f"fmp:divs:{symbol}", ("FMP", lambda: P.fmp.dividends(symbol)), f"dividends {symbol}"))
    pay = {r.get("date"): r.get("paymentDate") for r in fm if r.get("date")}
    out = [{"ex_date": r["date"], "pay_date": pay.get(r["date"]) or None, "amount": r["amount"],
            "source": "Yahoo (yfinance)" + (" + FMP pay date" if pay.get(r["date"]) else "")} for r in yh if r.get("date")]
    if not out:
        out = [{"ex_date": r["date"], "pay_date": r.get("paymentDate") or None, "amount": r.get("dividend") or r.get("adjDividend"), "source": "FMP"}
               for r in fm if r.get("date")]
    return out


async def suggestions(portfolio: str) -> dict:
    """Dividends and splits from real history while you held the shares, not yet in the ledger. You confirm each."""
    from .paper import _splits
    t = await txs(portfolio)
    if not t:
        return {"suggestions": [], "errors": {}}
    syms = sorted({x["symbol"] for x in t if x["symbol"] and x["type"] in ("buy", "reinvest")})
    dismissed = {r["key"] for r in await get_db().fetchall("SELECT key FROM ledger_dismissed WHERE portfolio=?", (portfolio,))}
    divs, splits = await asyncio.gather(asyncio.gather(*(dividend_history(s) for s in syms)), asyncio.gather(*(_splits(s) for s in syms)))
    out, errors = [], {}
    first = min(x["date"] for x in t)
    for s, dv, sp in zip(syms, divs, splits):
        recorded_div = [x for x in t if x["symbol"] == s and x["type"] in ("dividend", "reinvest")]
        for d in dv:
            ex = d.get("ex_date")
            if not ex or ex < first or not d.get("amount"):
                continue
            held = replay(t, upto=(date.fromisoformat(ex) - timedelta(days=1)).isoformat()).qty(s)
            if held <= 0:
                continue
            pay = d.get("pay_date")
            ref = pay or ex
            if any(abs((date.fromisoformat(x["date"]) - date.fromisoformat(ref)).days) <= 20 for x in recorded_div):
                continue
            if ref > date.today().isoformat():
                continue
            key = f"div:{s}:{ex}"
            if key in dismissed:
                continue
            out.append({"key": key, "kind": "dividend", "symbol": s, "ex_date": ex, "pay_date": pay, "per_share": d["amount"], "shares": held,
                        "amount": round(held * d["amount"], 2), "source": d.get("source"),
                        "note": None if pay else "pay date not provided by the source — the ex-date is used as the transaction date"})
        recorded_split = [x for x in t if x["symbol"] == s and x["type"] == "split"]
        for sp_ in sp:
            sd = sp_["date"]
            if sd < first:
                continue
            held = replay(t, upto=(date.fromisoformat(sd) - timedelta(days=1)).isoformat()).qty(s)
            if held <= 0 or any(abs((date.fromisoformat(x["date"]) - date.fromisoformat(sd)).days) <= 5 for x in recorded_split):
                continue
            key = f"split:{s}:{sd}"
            if key in dismissed:
                continue
            out.append({"key": key, "kind": "split", "symbol": s, "date": sd, "ratio": sp_["ratio"], "shares": held,
                        "shares_after": held * sp_["ratio"], "source": "Yahoo (yfinance)"})
    out.sort(key=lambda x: x.get("pay_date") or x.get("ex_date") or x.get("date"), reverse=True)
    return {"suggestions": out, "errors": errors}


async def accept_suggestion(portfolio: str, s: dict, mode: str = "cash") -> int:
    if s["kind"] == "split":
        return await add_tx(portfolio, {"type": "split", "date": s["date"], "symbol": s["symbol"], "qty": s["ratio"],
                                        "note": f"split {s['ratio']:g}-for-1 (from {s.get('source')})"}, source="suggestion", ext_id=s["key"])
    d = s.get("pay_date") or s["ex_date"]
    if mode == "reinvest":
        from .backtest import bars
        rows, _ = await bars(s["symbol"], False, max(1.0, (date.today() - date.fromisoformat(d)).days / 365 + 0.1))
        px = next((r["c"] for r in rows if r["d"] == d), None)
        if px is None:
            raise LedgerError(f"no closing price for {s['symbol']} on {d} to reinvest at — record it manually")
        return await add_tx(portfolio, {"type": "reinvest", "date": d, "symbol": s["symbol"], "amount": s["amount"], "qty": round(s["amount"] / px, 6),
                                        "price": px, "note": f"dividend ${s['per_share']:g}/sh reinvested at the {d} close"}, source="suggestion", ext_id=s["key"])
    return await add_tx(portfolio, {"type": "dividend", "date": d, "symbol": s["symbol"], "amount": s["amount"],
                                    "note": f"${s['per_share']:g}/sh × {s['shares']:g} sh (ex {s['ex_date']}, {s.get('source')})"},
                        source="suggestion", ext_id=s["key"])


async def dismiss(portfolio: str, key: str) -> None:
    await get_db().execute("INSERT OR IGNORE INTO ledger_dismissed(portfolio, key) VALUES(?,?)", (portfolio, key))


async def performance(portfolio: str, benchmark: str = "SPY") -> dict:
    from .backtest import bars
    from .paper import _splits
    t = await txs(portfolio)
    if not t:
        raise LedgerError("no transactions yet")
    start = min(x["date"] for x in t)
    years = (date.today() - date.fromisoformat(start)).days / 365.25 + 0.1
    syms = sorted({x["symbol"] for x in t if x["symbol"] and x["type"] in ("buy", "reinvest")})
    bench_rows, _ = await bars(benchmark, True, years)
    days = [r["d"] for r in bench_rows if r["d"] >= start]
    if not days:
        raise LedgerError(f"your first transaction is dated {start} — returns need at least one trading day of closing prices after it"
                          + (" (positions migrated without a purchase date start today: edit their dates in TRANSACTIONS)"
                             if any((x.get("meta") or {}).get("date_unknown") for x in t) else ""))
    res = await asyncio.gather(*(bars(s, False, years) for s in syms), return_exceptions=True)
    spl = await asyncio.gather(*(_splits(s) for s in syms))
    closes, missing = {}, {}
    for s, r, sp in zip(syms, res, spl):
        if isinstance(r, Exception):
            missing[s] = getattr(r, "reason", str(r))
            continue
        closes[s] = {row["d"]: raw_close(row["c"], row["d"], sp) for row in r[0]}
    b = Book(tracked=any(x["type"] in ("deposit", "withdrawal") for x in t))
    ordered = sorted(t, key=lambda x: (x["date"], 0 if x["type"] in ("deposit", "split") else 1, x["id"]))
    i = 0
    values: list[float | None] = []
    flows_by_day: dict[str, float] = {}
    last_px: dict[str, float] = {}
    gaps = set()
    for d in days:
        n_before = len(b.flows)
        while i < len(ordered) and ordered[i]["date"] <= d:
            apply_tx(b, ordered[i])
            i += 1
        for fd, fa in b.flows[n_before:]:
            flows_by_day[d] = flows_by_day.get(d, 0.0) + fa
        v = b.cash if b.tracked else 0.0
        ok = True
        for s, lots in b.lots.items():
            q = sum(l["qty"] for l in lots)
            if q <= 0:
                continue
            px = (closes.get(s) or {}).get(d)
            if px is not None:
                last_px[s] = px
            elif s in last_px:
                px = last_px[s]           # no bar that day (halt): last close is the mark
            else:
                ok = False
                gaps.add(s)
                break
            v += q * px
        values.append(v if ok else None)
    series = twr_series(days, values, flows_by_day)
    if not series:
        raise LedgerError("not enough priced history to compute returns" + (f" (missing: {', '.join(sorted(gaps | set(missing)))})" if gaps or missing else ""))
    bmap = {r["d"]: r["c"] for r in bench_rows}
    b0 = bmap[series[0][0]]
    bench = [(d, bmap[d] / b0 * 100) for d, _ in series if d in bmap]
    twr = series[-1][1] / 100 - 1
    span = (date.fromisoformat(series[-1][0]) - date.fromisoformat(series[0][0])).days or 1
    bret = bench[-1][1] / 100 - 1 if bench else None
    final_v = next((v for v in reversed(values) if v is not None), None)
    cfs = [(d, -a) for d, a in b.flows] + ([(days[-1], final_v)] if final_v else [])
    irr = xirr(cfs)
    return {"portfolio": portfolio, "benchmark": benchmark, "start": series[0][0], "end": series[-1][0],
            "twr_pct": twr * 100, "twr_ann_pct": ((1 + twr) ** (365.25 / span) - 1) * 100 if span >= 365 else None,
            "benchmark_pct": bret * 100 if bret is not None else None,
            "benchmark_ann_pct": ((1 + bret) ** (365.25 / span) - 1) * 100 if bret is not None and span >= 365 else None,
            "irr_pct": irr * 100 if irr is not None else None, "series": [[d, v] for d, v in series], "benchmark_series": [[d, v] for d, v in bench],
            "final_value": final_v, "cash_tracked": b.tracked, "missing": missing, "unpriced": sorted(gaps),
            "notes": ["Time-weighted return (TWR) chains daily returns and removes the effect of deposits/withdrawals: "
                      "r = value ÷ (previous value + same-day flow) − 1. Annualised only for periods ≥ 1 year.",
                      "Money-weighted return (IRR/XIRR) is the annual rate that makes all your flows and today's value net to zero — "
                      "it reflects when you added or removed money.",
                      f"Holdings are valued at daily closes (split-adjusted history converted back to the share counts of each day); "
                      f"benchmark {benchmark} is total return (dividends reinvested).",
                      "Cash: " + ("tracked from your deposits/withdrawals." if b.tracked else
                                  "not tracked — buys count as money in, sales and cash dividends as money out.")]}


# ================================================================== CSV import
PRESETS = {
    "fidelity": {"label": "Fidelity (Accounts History)", "date": "Run Date", "action": "Action", "symbol": "Symbol", "qty": "Quantity",
                 "price": "Price ($)", "amount": "Amount ($)", "fees": ["Commission ($)", "Fees ($)"]},
    "schwab": {"label": "Schwab (Transactions)", "date": "Date", "action": "Action", "symbol": "Symbol", "qty": "Quantity",
               "price": "Price", "amount": "Amount", "fees": ["Fees & Comm"]},
    "vanguard": {"label": "Vanguard (Transaction history)", "date": "Trade Date", "action": "Transaction Type", "symbol": "Symbol",
                 "qty": "Shares", "price": "Share Price", "amount": "Net Amount", "fees": ["Commission Fees"]},
    "robinhood": {"label": "Robinhood (Activity report)", "date": "Activity Date", "action": "Trans Code", "symbol": "Instrument",
                  "qty": "Quantity", "price": "Price", "amount": "Amount", "fees": []},
}
# action text → type (first match wins; checked in this order)
ACTION_RULES = [
    ("reinvest", ("reinvest", "drip")),
    ("split", ("split", "spl")),
    ("dividend", ("dividend", "cdiv", "div ", "qualified div")),
    ("buy", ("bought", "buy")),
    ("sell", ("sold", "sell")),
    ("deposit", ("deposit", "funds received", "transfer received", "ach received", "moneylink transfer", "contribution", "ach")),
    ("withdrawal", ("withdraw", "disbursement", "funds sent")),
    ("fee", ("fee", "adr fee", "service charge")),
]


def _num(x) -> float | None:
    if x is None:
        return None
    s = str(x).strip().replace("$", "").replace(",", "")
    if not s or s in ("--", "-", "N/A"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def _date(x) -> str | None:
    s = str(x or "").strip().split(" as of ")[0].strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%d-%b-%Y"):
        try:
            from datetime import datetime
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def classify(action: str) -> str | None:
    a = f" {str(action or '').lower()} "
    for typ, keys in ACTION_RULES:
        if any(k in a for k in keys):
            return typ
    return None


def parse_csv(text: str, mapping: dict) -> dict:
    """mapping: {date, action, symbol, qty, price, amount, fees: [cols]} → (rows, unparsed)."""
    import csv
    import io
    lines = text.lstrip("﻿").splitlines()
    # broker exports often have title lines before the header: start at the first line containing the date column name
    start = next((i for i, l in enumerate(lines) if mapping.get("date") and mapping["date"] in l), 0)
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])))
    headers = reader.fieldnames or []
    need = [mapping.get(k) for k in ("date", "action")]
    missing = [c for c in need if not c or c not in headers]
    if missing:
        return {"headers": headers, "rows": [], "unparsed": [], "error": f"column(s) not found: {', '.join(str(m) for m in missing)}"}
    rows, bad = [], []
    for n, r in enumerate(reader, start=start + 2):
        if not any((v or "").strip() for v in r.values() if isinstance(v, str)):
            continue
        d = _date(r.get(mapping["date"]))
        action = r.get(mapping["action"]) or ""
        typ = classify(action)
        sym = (r.get(mapping.get("symbol") or "") or "").strip().upper() or None
        qty = _num(r.get(mapping.get("qty") or ""))
        price = _num(r.get(mapping.get("price") or ""))
        amount = _num(r.get(mapping.get("amount") or ""))
        fees = sum(abs(_num(r.get(c)) or 0) for c in (mapping.get("fees") or []))
        reason = None
        if not d:
            reason = f"unreadable date '{r.get(mapping['date'])}'"
        elif not typ:
            reason = f"unrecognised action '{action.strip()[:60]}'"
        tx = None
        if not reason:
            tx = {"type": typ, "date": d, "symbol": sym, "qty": abs(qty) if qty else None, "price": abs(price) if price else None,
                  "amount": abs(amount) if amount else None, "fees": fees, "note": action.strip()[:120]}
            if typ == "split":
                reason = "split rows don't state the ratio in most exports — add the split from the suggestions instead"
            else:
                try:
                    validate(tx)
                except LedgerError as e:
                    reason = str(e)
        if reason:
            bad.append({"line": n, "reason": reason, "raw": {k: v for k, v in r.items() if k}})
        else:
            rows.append({**tx, "line": n, "ext_id": f"{d}|{typ}|{sym}|{tx['qty']}|{tx['price']}|{tx['amount']}"})
    return {"headers": headers, "rows": rows, "unparsed": bad, "error": None}


async def import_csv(portfolio: str, text: str, mapping: dict, commit: bool) -> dict:
    res = parse_csv(text, mapping)
    if res["error"] or not commit:
        existing = {r["ext_id"] for r in await get_db().fetchall("SELECT ext_id FROM ledger_tx WHERE portfolio=? AND ext_id IS NOT NULL", (portfolio,))}
        for r in res["rows"]:
            r["duplicate"] = r["ext_id"] in existing
        return {**res, "committed": 0}
    existing = {r["ext_id"] for r in await get_db().fetchall("SELECT ext_id FROM ledger_tx WHERE portfolio=? AND ext_id IS NOT NULL", (portfolio,))}
    n = 0
    db = get_db()
    for r in res["rows"]:
        if r["ext_id"] in existing:
            continue
        v = validate(r)
        await db.execute(
            "INSERT INTO ledger_tx(portfolio, date, type, symbol, qty, price, amount, fees, note, source, ext_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (portfolio, v["date"], v["type"], v["symbol"], v["qty"], v["price"], v["amount"], v["fees"], v["note"], "import", r["ext_id"]))
        existing.add(r["ext_id"])
        n += 1
    await sync_positions(portfolio)
    return {**res, "committed": n}
