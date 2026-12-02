"""Paper options: multi-leg (combo) orders and option positions inside the paper accounts. SIMULATED.

Rules (shown to the user as well):
  * Option quotes are the free OPRA feed via Yahoo, delayed ≥15 minutes. A combo fills only during the regular session
    (09:30-16:00 ET), only from an option chain fetched in the last 2 minutes, and only when EVERY option leg has a
    two-sided quote. Each fill records the quotes used and says they are delayed.
  * Fills are all-or-none at the natural price of each leg (buy at the ask, sell at the bid). A limit combo fills only
    when that natural net price reaches the limit — mid-price fills are never assumed.
  * Requirement: per underlying, the worst-case settlement loss at expiration of the option positions (long options
    that expire before the shorts don't count as cover; 100 long shares cover one short call). That equals the Reg T
    spread requirement for verticals, condors and butterflies and the full cash-secured amount for short puts.
    Uncovered short calls need a margin account and use the standard naked formula
    (20% of the underlying − out-of-the-money amount, min 10%, plus the option's value).
  * Cash accounts reserve the requirement from cash; margin accounts add it to the margin requirement. Long options have
    no loan value.
  * Expiration: positions are cash-settled at intrinsic value using the underlying's official closing price on the
    expiration date. Real equity options settle in shares, and early assignment is not modelled.
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from ..core.cache import fetch
from ..core.db import get_db
from ..core.models import DataUnavailable, ProviderError, iso, utcnow
from ..providers.registry import P

log = logging.getLogger("atlas.paper.options")
NYZ = ZoneInfo("America/New_York")
FRESH_SECONDS = 120
OCC_RE = re.compile(r"^([A-Z.]{1,6})(\d{6})([CP])(\d{8})$")
CHAIN_TTL = 50


class ComboError(ValueError):
    pass


def parse_occ(contract: str) -> dict:
    m = OCC_RE.match(contract or "")
    if not m:
        raise ComboError(f"not an option contract symbol: {contract}")
    u, d, cp, k = m.groups()
    return {"underlying": u, "expiry": f"20{d[:2]}-{d[2:4]}-{d[4:]}", "kind": "call" if cp == "C" else "put", "strike": int(k) / 1000}


# ================================================================== marks cache (option chains)
@dataclass
class Mark:
    bid: float | None
    ask: float | None
    last: float | None
    last_trade: str | None
    fetched: datetime
    source: str = "Yahoo (yfinance) · OPRA, delayed ≥15 min"

    def two_sided(self) -> bool:
        return bool(self.bid and self.ask and self.bid > 0 and self.ask > 0 and self.ask >= self.bid)

    def mark(self) -> tuple[float | None, str]:
        if self.two_sided():
            return (self.bid + self.ask) / 2, "mid"
        if self.last:
            return self.last, "last trade (no two-sided quote)"
        return None, "no quote"

    def snapshot(self) -> dict:
        return {"bid": self.bid, "ask": self.ask, "last": self.last, "last_trade": self.last_trade, "fetched": iso(self.fetched),
                "source": self.source, "delay": "OPRA quotes via Yahoo are delayed by at least 15 minutes"}


_marks: dict[str, Mark] = {}
_spots: dict[str, tuple[float, datetime]] = {}
_last_fetch: dict[tuple[str, str], float] = {}


async def refresh_chain(underlying: str, expiry: str) -> None:
    s = await fetch(f"popt:{underlying}:{expiry}", CHAIN_TTL, [("Yahoo (yfinance)", lambda: P.yahoo.option_chain(underlying, expiry))],
                    f"option chain {underlying} {expiry}")
    fetched = datetime.fromisoformat(s.meta.fetched_at.replace("Z", "+00:00"))
    for r in s.data["calls"] + s.data["puts"]:
        if r.get("contract"):
            _marks[r["contract"]] = Mark(r.get("bid"), r.get("ask"), r.get("last"), r.get("last_trade"), fetched)
    _last_fetch[(underlying, expiry)] = time.time()


async def refresh(pairs: set[tuple[str, str]], min_age: float, max_fetch: int = 8) -> list[str]:
    errs = []
    due = sorted(pairs, key=lambda p: _last_fetch.get(p, 0))
    n = 0
    for u, e in due:
        if time.time() - _last_fetch.get((u, e), 0) < min_age:
            continue
        if n >= max_fetch:
            break
        n += 1
        try:
            await refresh_chain(u, e)
        except DataUnavailable as ex:
            _last_fetch[(u, e)] = time.time()
            errs.append(f"{u} {e}: {ex.reason}")
    return errs


def set_spot(symbol: str, price: float | None, at: datetime) -> None:
    if price:
        _spots[symbol] = (price, at)


# ================================================================== pure math (unit-tested)
def intrinsic(kind: str, S: float, K: float) -> float:
    return max(S - K, 0.0) if kind == "call" else max(K - S, 0.0)


def naked_call_req(S: float, K: float, mark: float) -> float:
    otm = max(K - S, 0.0)
    return 100 * (max(0.20 * S - otm, 0.10 * S) + mark)


def underlying_requirement(opts: list[dict], long_shares: float, spot: float | None, marks: dict[str, float | None]) -> dict:
    """opts: this underlying's option positions [{contract, kind, strike, expiry, qty(+long/−short)}].
    Returns {"requirement", "uncovered_calls", "detail"} — requirement is None if it can't be computed (no spot for naked)."""
    shorts = [o for o in opts if o["qty"] < 0]
    if not shorts:
        return {"requirement": 0.0, "uncovered_calls": 0, "detail": "long options only — paid in full"}
    min_short_exp = min(o["expiry"] for o in shorts)
    longs = [o for o in opts if o["qty"] > 0 and o["expiry"] >= min_short_exp]
    short_calls = sorted([o for o in shorts if o["kind"] == "call"], key=lambda o: o["strike"])
    n_short_calls = -sum(o["qty"] for o in short_calls)
    covered = min(math.floor(max(long_shares, 0) / 100), n_short_calls)
    slope = 100 * (sum(o["qty"] for o in longs if o["kind"] == "call") - n_short_calls + covered)
    uncovered = max(0, int(round(-slope / 100)))
    naked = 0.0
    shorts_left = [dict(o) for o in shorts]
    if uncovered:
        if spot is None:
            return {"requirement": None, "uncovered_calls": uncovered, "detail": "needs the underlying price for the naked-call formula"}
        # the lowest-strike short calls are treated as the uncovered ones (most conservative)
        left = uncovered
        for o in shorts_left:
            if o["kind"] != "call" or left <= 0:
                continue
            take = min(left, -o["qty"])
            naked += take * naked_call_req(spot, o["strike"], marks.get(o["contract"]) or 0.0)
            o["qty"] += take
            left -= take
        shorts_left = [o for o in shorts_left if o["qty"] < 0]
    pos = longs + shorts_left
    strikes = sorted({o["strike"] for o in pos})

    def f(S):
        return sum(o["qty"] * 100 * intrinsic(o["kind"], S, o["strike"]) for o in pos) + covered * 100 * S
    liability = max(0.0, -min([f(0.0)] + [f(k) for k in strikes])) if pos else 0.0
    return {"requirement": liability + naked, "uncovered_calls": uncovered,
            "detail": f"settlement liability ${liability:,.2f}" + (f" + naked calls ${naked:,.2f}" if naked else "")
                      + (f"; {covered} call(s) covered by shares" if covered else "")}


def option_overlay(account_type: str, opt_rows: list[dict], stock_qty: dict[str, float], marks: dict[str, float | None],
                   spots: dict[str, float]) -> dict:
    """Value and requirement of a set of option positions (no I/O). Used for account values and pre-trade checks."""
    long_v = short_v = 0.0
    unpriced, rows, errors, details = [], [], [], {}
    req_total = 0.0
    by_u: dict[str, list[dict]] = {}
    for o in opt_rows:
        by_u.setdefault(o["underlying"], []).append(o)
        m = marks.get(o["contract"])
        if m is None:
            unpriced.append(o["contract"])
            rows.append({**o, "mark": None, "market_value": None, "unrealized": None})
            continue
        mv = o["qty"] * 100 * m
        if o["qty"] > 0:
            long_v += mv
        else:
            short_v += -mv
        rows.append({**o, "mark": m, "market_value": mv, "unrealized": (m - o["avg_cost"]) * o["qty"] * 100})
    for u, opts in by_u.items():
        r = underlying_requirement(opts, stock_qty.get(u, 0.0), spots.get(u), marks)
        details[u] = r
        if r["requirement"] is None:
            errors.append(f"{u}: {r['detail']}")
            continue
        if r["uncovered_calls"] and account_type != "margin":
            errors.append(f"{u}: {r['uncovered_calls']} uncovered short call(s) — needs a margin account")
        req_total += r["requirement"]
    return {"long_value": long_v, "short_value": short_v, "unpriced": unpriced, "rows": rows, "requirement": req_total,
            "errors": errors, "details": details}


def net_position(qty: float, avg: float, delta: float, price: float) -> tuple[float, float, float]:
    """Apply a signed trade to a signed position. Returns (new_qty, new_avg, realized per unit-multiplier)."""
    realized = 0.0
    if qty == 0 or (qty > 0) == (delta > 0):
        new = qty + delta
        return new, (avg * abs(qty) + price * abs(delta)) / abs(new), 0.0
    closing = min(abs(qty), abs(delta))
    realized = (price - avg) * closing if qty > 0 else (avg - price) * closing
    new = qty + delta
    if abs(new) < 1e-9:
        return 0.0, 0.0, realized
    if (new > 0) == (qty > 0):
        return new, avg, realized
    return new, price, realized            # flipped: the remainder opens at the trade price


@dataclass
class ComboEval:
    action: str                       # "fill" | "wait"
    reason: str
    natural: float | None = None      # net points per combo (+ debit / − credit)
    prices: list | None = None
    quotes: list | None = None


def evaluate_combo(order: dict, legs: list[dict], marks: dict[str, Mark], stock_pq, now: datetime, state: str) -> ComboEval:
    if state != "regular":
        return ComboEval("wait", "options trade only in the regular session (09:30–16:00 ET)")
    prices, quotes, natural = [], [], 0.0
    for l in legs:
        if l["kind"] == "stock":
            pq = stock_pq
            if pq is None:
                return ComboEval("wait", f"no quote for {order['underlying']}")
            fresh_ba = pq.bid and pq.ask and pq.ba_time and (now - pq.ba_time).total_seconds() <= FRESH_SECONDS
            fresh_last = pq.last and pq.last_time and (now - pq.last_time).total_seconds() <= FRESH_SECONDS
            if fresh_ba:
                px = pq.ask if l["side"] == "buy" else pq.bid
            elif fresh_last:
                px = pq.last
            else:
                return ComboEval("wait", f"stock quote for {order['underlying']} is older than 2 minutes")
            quotes.append({"leg": l["contract"], **pq.snapshot()})
        else:
            m = marks.get(l["contract"])
            if m is None:
                return ComboEval("wait", f"waiting for a quote for {l['contract']}")
            if (now - m.fetched).total_seconds() > FRESH_SECONDS:
                return ComboEval("wait", f"option quotes for {l['contract']} are being refreshed (older than 2 min)")
            if not m.two_sided():
                return ComboEval("wait", f"no two-sided quote for {l['contract']} (bid {m.bid} / ask {m.ask})")
            px = m.ask if l["side"] == "buy" else m.bid
            quotes.append({"leg": l["contract"], **m.snapshot()})
        prices.append(px)
        mult = 1 if l["kind"] == "stock" else 100
        natural += (1 if l["side"] == "buy" else -1) * l["ratio"] * mult * px / 100
    if order["order_type"] == "limit" and natural > order["limit_net"] + 1e-9:
        return ComboEval("wait", f"natural price {natural:+.2f} has not reached the limit {order['limit_net']:+.2f}", natural, prices, quotes)
    return ComboEval("fill", "filled at the natural price of each leg", natural, prices, quotes)


# ================================================================== orders
def _clean_legs(underlying: str, legs: list[dict]) -> list[dict]:
    if not legs or len(legs) > 8:
        raise ComboError("a combo needs 1–8 legs")
    out = []
    for l in legs:
        side = str(l.get("side", "")).lower()
        if side not in ("buy", "sell"):
            raise ComboError("leg side must be buy or sell")
        ratio = l.get("ratio", l.get("qty", 1))
        if not isinstance(ratio, (int, float)) or ratio <= 0 or ratio != int(ratio):
            raise ComboError("leg ratios must be whole numbers > 0")
        if str(l.get("kind")).lower() == "stock":
            out.append({"kind": "stock", "side": side, "ratio": int(ratio), "contract": underlying, "strike": None, "expiry": None})
            continue
        info = parse_occ(str(l.get("contract", "")))
        if info["underlying"] != underlying.replace("-", "."):
            raise ComboError(f"{l.get('contract')} is not an option on {underlying}")
        out.append({"kind": info["kind"], "side": side, "ratio": int(ratio), "contract": l["contract"], "strike": info["strike"],
                    "expiry": info["expiry"]})
    if len({l["contract"] for l in out}) != len(out):
        raise ComboError("each contract may appear only once in a combo")
    return out


async def option_positions(aid: int) -> list[dict]:
    return await get_db().fetchall("SELECT * FROM paper_option_positions WHERE account_id=? ORDER BY underlying, expiry, strike", (aid,))


def _marks_value(contracts: list[str]) -> dict[str, float | None]:
    return {c: (_marks[c].mark()[0] if c in _marks else None) for c in contracts}


def _after_trade(opt_rows: list[dict], stock_qty: dict[str, float], legs: list[dict], quantity: int, prices: list[float]) -> tuple[list[dict], dict]:
    rows = {r["contract"]: dict(r) for r in opt_rows}
    sq = dict(stock_qty)
    for l, px in zip(legs, prices):
        d = (1 if l["side"] == "buy" else -1) * l["ratio"] * quantity
        if l["kind"] == "stock":
            sq[l["contract"]] = sq.get(l["contract"], 0.0) + d
            continue
        r = rows.get(l["contract"]) or {"contract": l["contract"], "underlying": parse_occ(l["contract"])["underlying"], "kind": l["kind"],
                                       "strike": l["strike"], "expiry": l["expiry"], "qty": 0.0, "avg_cost": 0.0}
        q, a, _ = net_position(r["qty"], r["avg_cost"], d, px)
        r.update(qty=q, avg_cost=a)
        rows[l["contract"]] = r
    return [r for r in rows.values() if abs(r["qty"]) > 1e-9], sq


async def preview_combo(aid: int, body: dict, now: datetime | None = None) -> dict:
    from . import paper as PA
    from .strat import priced_legs
    now = now or utcnow()
    acc = await PA.get_account(aid)
    und = str(body.get("underlying", "")).upper()
    quantity = body.get("quantity", 1)
    if not isinstance(quantity, (int, float)) or quantity < 1 or quantity != int(quantity):
        raise ComboError("quantity must be a whole number ≥ 1")
    quantity = int(quantity)
    order_type = body.get("order_type", "limit")
    if order_type not in ("market", "limit"):
        raise ComboError("order type must be market or limit")
    limit_net = body.get("limit_net")
    if order_type == "limit" and not isinstance(limit_net, (int, float)):
        raise ComboError("a limit combo needs a net price (+ debit / − credit, per share)")
    tif = body.get("tif", "DAY")
    if tif not in ("DAY", "GTC"):
        raise ComboError("time in force must be DAY or GTC")
    raw = body.get("legs") or []
    # price the legs from the server-side chain (and get contract symbols)
    strat_legs = [{"kind": l.get("kind"), "side": l.get("side"), "qty": l.get("ratio", l.get("qty", 1)), "strike": l.get("strike"),
                   "expiry": l.get("expiry")} for l in raw]
    priced, ctx = await priced_legs(und, strat_legs, "natural")
    legs = _clean_legs(und, [{"kind": p["kind"], "side": p["side"], "ratio": p["qty"], "contract": p["contract"]} for p in priced])
    warnings, errors = [], []
    nat = 0.0
    mid = 0.0
    nat_ok = True
    for p, l in zip(priced, legs):
        mult = 1 if l["kind"] == "stock" else 100
        sg = 1 if l["side"] == "buy" else -1
        bid, ask = p.get("bid"), p.get("ask")
        if bid and ask and bid > 0 and ask > 0:
            nat += sg * l["ratio"] * mult * (ask if sg > 0 else bid) / 100
            mid += sg * l["ratio"] * mult * (bid + ask) / 2 / 100
        else:
            nat_ok = False
            errors.append(f"No two-sided quote for {p['contract']} right now") if l["kind"] != "stock" else warnings.append(
                f"No bid/ask for {und} — the stock leg would use the last trade")
    state = PA.session_state(now)
    if state != "regular":
        warnings.append("Options trade only in the regular session — the order will wait for the next one" if tif == "GTC" or state != "closed"
                        else "Market closed — the order will wait for the next regular session")
    if order_type == "limit" and nat_ok and limit_net < nat - 1e-9:
        warnings.append(f"Limit {limit_net:+.2f} is better than the natural price {nat:+.2f}: it fills only if the market moves to it "
                        "(mid-price fills are not assumed)")
    warnings.append("Option quotes are delayed ≥15 minutes (free OPRA feed via Yahoo)")
    # requirement after the trade, at natural prices
    db = get_db()
    opt_rows = await option_positions(aid)
    stock_rows = await PA.positions(aid)
    sq = {r["symbol"]: r["qty"] for r in stock_rows}
    prices = [(p.get("ask") if l["side"] == "buy" else p.get("bid")) or p.get("last") or 0.0 for p, l in zip(priced, legs)]
    after_rows, sq_after = _after_trade(opt_rows, sq, legs, quantity, prices)
    for l in legs:
        if l["kind"] != "stock" and l["contract"] not in _marks:
            p = next(x for x in priced if x["contract"] == l["contract"])
            _marks[l["contract"]] = Mark(p.get("bid"), p.get("ask"), p.get("last"), p.get("last_trade"), now)
    if ctx["spot"]:
        set_spot(und, ctx["spot"], now)
    spots = {u: v for u, (v, _) in _spots.items()}
    ov_after = option_overlay(acc["account_type"], after_rows, sq_after, _marks_value([r["contract"] for r in after_rows]), spots)
    ov_before = option_overlay(acc["account_type"], opt_rows, sq, _marks_value([r["contract"] for r in opt_rows]), spots)
    errors += [e for e in ov_after["errors"] if e not in ov_before["errors"]]
    s = {**PA.DEFAULT_SETTINGS, **acc["settings"]}
    contracts = sum(l["ratio"] for l in legs if l["kind"] != "stock") * quantity
    commission = round(s["commission_per_trade"] + s.get("commission_per_contract", 0.0) * contracts, 2)
    cost = nat * 100 * quantity if nat_ok else None
    if cost is not None and not errors:
        stock_q = await PA.get_quotes(sorted({r["symbol"] for r in stock_rows} | {und}))
        val = PA.valuation(acc, stock_rows, stock_q, opt=ov_before)
        if acc["account_type"] == "cash":
            avail = acc["cash"] - ov_before["requirement"]
            need = cost + commission + (ov_after["requirement"] - ov_before["requirement"])
            if need > avail + 1e-6:
                errors.append(f"insufficient cash: this combo needs ${need:,.2f} (cost + requirement change), available ${avail:,.2f}")
        elif val["equity"] is None:
            errors.append(f"cannot verify buying power — {val['equity_reason']}")
        else:
            excess = (val["equity"] - ov_before["long_value"]) - val["initial_requirement"]
            need = max(0.0, cost) + commission + (ov_after["requirement"] - ov_before["requirement"])
            if need > excess + 1e-6:
                errors.append(f"insufficient margin excess: needs ${need:,.2f}, available ${excess:,.2f}")
    return {"underlying": und, "legs": [{**l, "bid": p.get("bid"), "ask": p.get("ask"), "last": p.get("last")} for l, p in zip(legs, priced)],
            "quantity": quantity, "order_type": order_type, "limit_net": limit_net, "tif": tif,
            "natural": nat if nat_ok else None, "mid": mid if nat_ok else None, "est_cost": cost, "commission": commission,
            "requirement_before": ov_before["requirement"], "requirement_after": ov_after["requirement"],
            "requirement_detail": ov_after["details"].get(und, {}).get("detail"),
            "warnings": warnings, "errors": errors, "session": state, "simulated": True, "chain_meta": ctx["chain_meta"]}


async def submit_combo(aid: int, body: dict, now: datetime | None = None) -> dict:
    from . import paper as PA
    now = now or utcnow()
    pv = await preview_combo(aid, body, now)
    if pv["errors"]:
        raise ComboError("; ".join(pv["errors"]))
    legs = [{k: l[k] for k in ("kind", "side", "ratio", "contract", "strike", "expiry")} for l in pv["legs"]]
    cid = await get_db().execute(
        "INSERT INTO paper_combo_orders(account_id, underlying, legs, quantity, order_type, limit_net, tif, session_date, status, reason, strategy) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, pv["underlying"], json.dumps(legs), pv["quantity"], pv["order_type"], pv["limit_net"], pv["tif"],
         PA.session_date_for(now, False), "working", "submitted", str(body.get("strategy") or "")[:60] or None))
    await engine.process(now, force_refresh=True)
    return await get_combo(cid)


async def get_combo(cid: int) -> dict:
    r = await get_db().fetchone("SELECT * FROM paper_combo_orders WHERE id=?", (cid,))
    if not r:
        raise ComboError("unknown combo order")
    r["legs"] = json.loads(r["legs"])
    return r


async def cancel_combo(cid: int, reason: str = "cancelled by user") -> None:
    r = await get_combo(cid)
    if r["status"] != "working":
        raise ComboError(f"order is {r['status']}, not working")
    await get_db().execute("UPDATE paper_combo_orders SET status='cancelled', reason=?, updated=unixepoch() WHERE id=? AND status='working'", (reason, cid))


async def combos(aid: int, limit: int = 200) -> list[dict]:
    rows = await get_db().fetchall("SELECT * FROM paper_combo_orders WHERE account_id=? ORDER BY created DESC, id DESC LIMIT ?", (aid, limit))
    for r in rows:
        r["legs"] = json.loads(r["legs"])
    return rows


async def close_position(aid: int, contract: str, order_type: str = "market", limit_net: float | None = None) -> dict:
    p = await get_db().fetchone("SELECT * FROM paper_option_positions WHERE account_id=? AND contract=?", (aid, contract))
    if not p:
        raise ComboError("no such option position")
    side = "sell" if p["qty"] > 0 else "buy"
    return await submit_combo(aid, {"underlying": p["underlying"], "quantity": int(abs(p["qty"])), "order_type": order_type,
                                    "limit_net": limit_net, "tif": "DAY", "strategy": "close position",
                                    "legs": [{"kind": p["kind"], "side": side, "ratio": 1, "strike": p["strike"], "expiry": p["expiry"]}]})


async def apply_combo_fill(order: dict, legs: list[dict], ev: ComboEval, now: datetime) -> dict | None:
    from . import paper as PA
    db = get_db()
    async with db.tx() as c:
        cur = await c.execute("SELECT status FROM paper_combo_orders WHERE id=?", (order["id"],))
        st = await cur.fetchone()
        if not st or st["status"] != "working":
            return None
        cur = await c.execute("SELECT * FROM paper_accounts WHERE id=?", (order["account_id"],))
        acc = dict(await cur.fetchone())
        acc["settings"] = {**PA.DEFAULT_SETTINGS, **json.loads(acc["settings"] or "{}")}
        cur = await c.execute("SELECT * FROM paper_option_positions WHERE account_id=?", (order["account_id"],))
        opt_rows = [dict(r) for r in await cur.fetchall()]
        cur = await c.execute("SELECT symbol, qty, avg_cost, opened FROM paper_positions WHERE account_id=?", (order["account_id"],))
        stock_rows = [dict(r) for r in await cur.fetchall()]
        q = int(order["quantity"])
        sq = {r["symbol"]: r["qty"] for r in stock_rows}
        after_rows, sq_after = _after_trade(opt_rows, sq, legs, q, ev.prices)
        spots = {u: v for u, (v, _) in _spots.items()}
        marks_now = _marks_value(list({r["contract"] for r in opt_rows} | {r["contract"] for r in after_rows}))
        ov_b = option_overlay(acc["account_type"], opt_rows, sq, marks_now, spots)
        ov_a = option_overlay(acc["account_type"], after_rows, sq_after, marks_now, spots)
        cost = ev.natural * 100 * q
        contracts = sum(l["ratio"] for l in legs if l["kind"] != "stock") * q
        commission = round(acc["settings"]["commission_per_trade"] + acc["settings"].get("commission_per_contract", 0.0) * contracts, 2)
        errs = [e for e in ov_a["errors"] if e not in ov_b["errors"]]
        if not errs:
            if acc["account_type"] == "cash":
                if any(v < -1e-9 for k, v in sq_after.items() if k == order["underlying"]):
                    errs.append("short stock needs a margin account")
                if acc["cash"] - cost - commission - ov_a["requirement"] < -1e-6:
                    errs.append(f"insufficient cash: needs ${cost + commission + ov_a['requirement'] - ov_b['requirement']:,.2f} incl. requirement")
            else:
                val = PA.valuation(acc, stock_rows, PA._quotes_cache or {}, opt=ov_b)
                if val["equity"] is not None:
                    excess = (val["equity"] - ov_b["long_value"]) - val["initial_requirement"]
                    need = max(0.0, cost) + commission + (ov_a["requirement"] - ov_b["requirement"])
                    if need > excess + 1e-6:
                        errs.append(f"insufficient margin excess: needs ${need:,.2f}, available ${excess:,.2f}")
        if errs:
            await c.execute("UPDATE paper_combo_orders SET status='rejected', reason=?, updated=unixepoch() WHERE id=?", ("; ".join(errs), order["id"]))
            return {"rejected": True, "reason": "; ".join(errs), "combo_id": order["id"], "symbol": order["underlying"], "account_id": order["account_id"]}
        ts = now.timestamp()
        fills = []
        cash = acc["cash"] - cost - commission
        for i, (l, px, qt) in enumerate(zip(legs, ev.prices, ev.quotes)):
            d = (1 if l["side"] == "buy" else -1) * l["ratio"] * q
            if l["kind"] == "stock":
                p = next((r for r in stock_rows if r["symbol"] == l["contract"]), None)
                nq, na, rz = net_position(p["qty"] if p else 0.0, p["avg_cost"] if p else 0.0, d, px)
                if abs(nq) < 1e-9:
                    await c.execute("DELETE FROM paper_positions WHERE account_id=? AND symbol=?", (order["account_id"], l["contract"]))
                elif p:
                    await c.execute("UPDATE paper_positions SET qty=?, avg_cost=? WHERE account_id=? AND symbol=?", (nq, na, order["account_id"], l["contract"]))
                else:
                    await c.execute("INSERT INTO paper_positions(account_id, symbol, qty, avg_cost, opened) VALUES(?,?,?,?,?)",
                                    (order["account_id"], l["contract"], nq, na, ts))
                realized = rz if rz else None
            else:
                p = next((r for r in opt_rows if r["contract"] == l["contract"]), None)
                nq, na, rz = net_position(p["qty"] if p else 0.0, p["avg_cost"] if p else 0.0, d, px)
                if abs(nq) < 1e-9:
                    await c.execute("DELETE FROM paper_option_positions WHERE account_id=? AND contract=?", (order["account_id"], l["contract"]))
                elif p:
                    await c.execute("UPDATE paper_option_positions SET qty=?, avg_cost=? WHERE account_id=? AND contract=?",
                                    (nq, na, order["account_id"], l["contract"]))
                else:
                    await c.execute("INSERT INTO paper_option_positions(account_id, contract, underlying, kind, strike, expiry, qty, avg_cost, opened) "
                                    "VALUES(?,?,?,?,?,?,?,?,?)", (order["account_id"], l["contract"], order["underlying"], l["kind"], l["strike"],
                                                                  l["expiry"], nq, na, ts))
                realized = rz * 100 if rz else None
            leg_comm = commission if i == 0 else 0.0
            cur = await c.execute(
                "INSERT INTO paper_fills(order_id, account_id, symbol, side, qty, price, commission, fees, realized, quote, note, filled_at, combo_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (0, order["account_id"], l["contract"], l["side"], abs(d), px, leg_comm, 0.0, realized, json.dumps(qt),
                 f"combo #{order['id']} leg {i + 1}" + (" · option quote delayed ≥15 min" if l["kind"] != "stock" else ""), ts, order["id"]))
            fills.append({"id": cur.lastrowid, "symbol": l["contract"], "side": l["side"], "qty": abs(d), "price": px, "realized": realized})
        await c.execute("UPDATE paper_accounts SET cash=? WHERE id=?", (cash, order["account_id"]))
        await c.execute("UPDATE paper_combo_orders SET status='filled', fill_net=?, filled_at=?, reason=?, updated=unixepoch() WHERE id=?",
                        (ev.natural, ts, ev.reason, order["id"]))
    return {"combo_id": order["id"], "account_id": order["account_id"], "account": acc["name"], "symbol": order["underlying"],
            "side": "combo", "qty": q, "price": ev.natural, "net": ev.natural, "legs": fills, "commission": commission,
            "note": f"combo filled at natural {ev.natural:+.2f} per share (option quotes delayed ≥15 min)", "filled_at": iso(now)}


# ================================================================== engine
async def process_expirations(now: datetime) -> list[dict]:
    from .tools import daily_closes
    db = get_db()
    today = now.astimezone(NYZ).date()
    after_close = now.astimezone(NYZ).time() >= dtime(16, 15)
    rows = await db.fetchall("SELECT * FROM paper_option_positions WHERE expiry<=?", (today.isoformat(),))
    done = []
    for p in rows:
        if p["expiry"] == today.isoformat() and not after_close:
            continue
        try:
            closes = await daily_closes(p["underlying"], "1Y")
        except DataUnavailable:
            continue
        close = closes.get(p["expiry"])
        if close is None:
            continue      # the official close for that day isn't available yet — try again later, never guess
        intr = intrinsic(p["kind"], close, p["strike"])
        amount = p["qty"] * 100 * intr
        realized = (intr - p["avg_cost"]) * p["qty"] * 100
        key = f"optexp:{p['account_id']}:{p['contract']}:{p['opened']}"
        async with db.tx() as c:
            cur = await c.execute("SELECT 1 FROM paper_events WHERE ref_key=?", (key,))
            if await cur.fetchone():
                continue
            await c.execute("UPDATE paper_accounts SET cash=cash+? WHERE id=?", (amount, p["account_id"]))
            await c.execute("DELETE FROM paper_option_positions WHERE account_id=? AND contract=?", (p["account_id"], p["contract"]))
            await c.execute("INSERT INTO paper_events(account_id, kind, symbol, amount, details, ref_key, effective) VALUES(?,?,?,?,?,?,?)",
                            (p["account_id"], "option_expiration", p["contract"], amount,
                             json.dumps({"underlying": p["underlying"], "close": close, "strike": p["strike"], "kind": p["kind"], "qty": p["qty"],
                                         "intrinsic": intr, "realized": realized, "status": "exercised (cash)" if intr > 0 else "expired worthless",
                                         "note": "SIMULATED: cash-settled at intrinsic value on the official close; real equity options settle in shares"}),
                             key, p["expiry"]))
            await c.execute("UPDATE paper_combo_orders SET status='expired', reason='a leg expired', updated=unixepoch() "
                            "WHERE account_id=? AND status='working' AND legs LIKE ?", (p["account_id"], f'%{p["contract"]}%'))
        done.append({"contract": p["contract"], "amount": amount, "realized": realized})
    return done


class OptionsEngine:
    def __init__(self) -> None:
        self._last_exp = 0.0
        self.errors: list[str] = []

    async def process(self, now: datetime | None = None, force_refresh: bool = False) -> list[dict]:
        from . import paper as PA
        now = now or utcnow()
        db = get_db()
        state = PA.session_state(now)
        out: list[dict] = []
        working = await db.fetchall("SELECT * FROM paper_combo_orders WHERE status='working' ORDER BY created, id")
        live = []
        for o in working:
            if o["tif"] == "DAY" and o["session_date"] and now >= PA.session_end(o["session_date"], False):
                await db.execute("UPDATE paper_combo_orders SET status='expired', reason=?, updated=unixepoch() WHERE id=? AND status='working'",
                                 (f"DAY order expired at the end of the {o['session_date']} session", o["id"]))
            else:
                o["legs"] = json.loads(o["legs"])
                live.append(o)
        pos = await db.fetchall("SELECT DISTINCT underlying, expiry FROM paper_option_positions")
        order_pairs = {(o["underlying"], l["expiry"]) for o in live for l in o["legs"] if l["kind"] != "stock"}
        pos_pairs = {(r["underlying"], r["expiry"]) for r in pos}
        if state == "regular":
            self.errors = await refresh(order_pairs, 0 if force_refresh else 45)
            self.errors += await refresh(pos_pairs - order_pairs, 120, max_fetch=4)
        else:
            self.errors = await refresh(order_pairs | pos_pairs, 0 if force_refresh else 900, max_fetch=4)
        unds = sorted({o["underlying"] for o in live} | {r["underlying"] for r in pos})
        stock_q = {}
        if unds:
            try:
                stock_q = await PA.get_quotes(unds)
            except Exception as e:
                log.warning("underlying quotes unavailable: %s", e)
            for u, pq in stock_q.items():
                if pq.last:
                    set_spot(u, pq.last, pq.last_time or now)
        for o in live:
            ev = evaluate_combo(o, o["legs"], _marks, stock_q.get(o["underlying"]), now, state)
            if ev.action == "fill":
                res = await apply_combo_fill(o, o["legs"], ev, now)
                if res:
                    out.append(res)
            elif ev.reason != o["reason"]:
                await db.execute("UPDATE paper_combo_orders SET reason=? WHERE id=? AND status='working'", (ev.reason, o["id"]))
        if now.timestamp() - self._last_exp >= 1800 or force_refresh:
            self._last_exp = now.timestamp()
            try:
                await process_expirations(now)
            except Exception:
                log.exception("option expirations failed")
        return out


engine = OptionsEngine()


def overlay_for_account(account_type: str, opt_rows: list[dict], stock_rows: list[dict]) -> dict:
    """Cached-marks overlay for account views and snapshots (no network)."""
    sq = {r["symbol"]: r["qty"] for r in stock_rows}
    spots = {u: v for u, (v, _) in _spots.items()}
    ov = option_overlay(account_type, opt_rows, sq, _marks_value([r["contract"] for r in opt_rows]), spots)
    for r in ov["rows"]:
        m = _marks.get(r["contract"])
        r["mark_basis"] = m.mark()[1] if m else "no quote yet"
        r["quote"] = m.snapshot() if m else None
    return ov
