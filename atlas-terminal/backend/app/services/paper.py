"""PAPER / TICKET: simulated brokerage accounts filled ONLY by real, fresh quotes.

Rules (shown to the user as well):
  * Regular session (09:30-16:00 ET, NYSE calendar) by default; optional extended hours (04:00-09:30, 16:00-20:00)
    where only LIMIT orders execute, against pre/post-market prices.
  * Market orders fill at the ask (buys) / bid (sells) when a fresh bid/ask exists, otherwise at the last trade,
    flagged "filled at last - no bid/ask". Limit/stop orders trigger only when a real quote crosses the price.
  * Never fill on a quote older than 2 minutes while the market is open; the order keeps working with the reason.
  * Bid/ask comes from Yahoo's free quote, which can reflect a single venue rather than the national best bid/offer,
    so spreads may look wider than at a real broker.
  * No partial fills. Immediate settlement. Borrow availability for shorts is not modelled.
  * Cash account: no shorts, no leverage. Margin account: Reg T 50% initial (150% for shorts),
    maintenance 25% long / 30% short; margin calls are flagged (auto-liquidation only if enabled).
Every fill stores the quote snapshot that caused it.
Options (multi-leg combos from STRAT) follow the rules in paper_options.py: delayed OPRA quotes, natural-price fills,
regular session only, cash-settled expiration.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..core.cache import TTL, fetch
from ..core.db import get_db
from ..core.markets import EXCHANGES
from ..core.models import DataUnavailable, iso, utcnow
from ..providers.registry import P
from .quotes import batch_quotes, extended

log = logging.getLogger("atlas.paper")
NYZ = ZoneInfo("America/New_York")
NYSE = EXCHANGES["NY"]
STALE_SECONDS = 120
SIDES = ("buy", "sell", "sell_short", "buy_to_cover")
TYPES = ("market", "limit", "stop", "stop_limit", "trailing_stop")
DEFAULT_SETTINGS = {
    "commission_per_trade": 0.0,
    "commission_per_share": 0.0,
    "commission_per_contract": 0.0,
    "reg_fees": False,
    # SEC Section 31 and FINRA TAF defaults (2024 schedules) — editable because the rates change
    "sec_fee_rate": 0.0000278,
    "taf_per_share": 0.000166,
    "taf_max": 8.30,
    "extended_hours": False,
    "auto_liquidate": False,
}
INIT_MARGIN = 0.50          # Reg T initial (longs); shorts 150% total = proceeds + 50%
MAINT_LONG, MAINT_SHORT = 0.25, 0.30


class OrderError(ValueError):
    pass


# ================================================================== quotes
@dataclass
class PQ:
    symbol: str
    last: float | None = None
    last_time: datetime | None = None
    last_source: str | None = None
    last_freshness: str | None = None
    bid: float | None = None
    ask: float | None = None
    ba_time: datetime | None = None
    ba_source: str | None = None
    prev_close: float | None = None
    pre_price: float | None = None
    pre_time: datetime | None = None
    post_price: float | None = None
    post_time: datetime | None = None
    error: str | None = None

    def snapshot(self) -> dict:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = iso(v)
        return d


def _dt(s) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


async def get_quotes(symbols: list[str]) -> dict[str, PQ]:
    """Last trade from the primary quote chain (Finnhub, then Yahoo); bid/ask & pre/post from Yahoo."""
    syms = sorted(set(symbols))
    if not syms:
        return {}
    prim, ext = await asyncio.gather(batch_quotes(syms), extended(syms))
    out = {}
    for s in syms:
        q = prim.get(s) or {}
        d, m = q.get("data") or {}, q.get("meta") or {}
        e = ext.get(s) or {}
        ed, em = e.get("data") or {}, e.get("meta") or {}
        pq = PQ(symbol=s, last=d.get("last"), last_time=_dt(m.get("as_of")), last_source=m.get("source"),
                last_freshness=m.get("freshness"), prev_close=d.get("prev_close") or ed.get("prev_close"),
                error=(q.get("error") or {}).get("reason"))
        bid, ask = d.get("bid") or ed.get("bid"), d.get("ask") or ed.get("ask")
        if bid and ask:
            pq.bid, pq.ask = float(bid), float(ask)
            pq.ba_time = _dt(m.get("as_of")) if d.get("bid") else _dt(em.get("as_of"))
            pq.ba_source = m.get("source") if d.get("bid") else em.get("source")
        for k in ("pre", "post"):
            src = d if d.get(f"{k}_price") else ed
            setattr(pq, f"{k}_price", src.get(f"{k}_price"))
            setattr(pq, f"{k}_time", _dt(src.get(f"{k}_time")))
        out[s] = pq
    return out


# ================================================================== sessions
def session_state(now: datetime) -> str:
    """'regular' | 'pre' | 'post' | 'closed' for the NYSE calendar."""
    local = now.astimezone(NYZ)
    sess = NYSE.sessions_on(local.date())
    if not sess:
        return "closed"
    t = local.time()
    o, c = sess[0][0], sess[-1][1]
    if o <= t < c:
        return "regular"
    if dtime(4, 0) <= t < o:
        return "pre"
    if c <= t < dtime(20, 0):
        return "post"
    return "closed"


def session_date_for(now: datetime, extended: bool) -> str:
    """The trading session a newly placed order belongs to (DAY orders expire at its end)."""
    local = now.astimezone(NYZ)
    d = local.date()
    st = session_state(now)
    if st == "regular" or st == "pre" or (extended and st == "post"):
        return d.isoformat()
    d += timedelta(days=1)
    for _ in range(15):
        if NYSE.sessions_on(d):
            return d.isoformat()
        d += timedelta(days=1)
    return d.isoformat()


def session_end(session_date: str, extended: bool) -> datetime:
    d = date.fromisoformat(session_date)
    sess = NYSE.sessions_on(d)
    close = dtime(20, 0) if extended else (sess[-1][1] if sess else dtime(16, 0))
    return datetime.combine(d, close, tzinfo=NYZ).astimezone(timezone.utc)


# ================================================================== evaluation (pure)
@dataclass
class Eval:
    action: str                 # 'fill' | 'wait'
    price: float | None = None
    note: str | None = None     # attached to the fill
    reason: str | None = None   # why it is still working
    updates: dict = field(default_factory=dict)


def _age(now: datetime, t: datetime | None) -> float | None:
    return None if t is None else (now - t).total_seconds()


def evaluate(o: dict, pq: PQ | None, now: datetime, state: str) -> Eval:
    ext = bool(o.get("extended"))
    if state == "closed" or (state in ("pre", "post") and not ext):
        return Eval("wait", reason="queued: market closed" + (" (regular session only)" if not ext else ""))
    if pq is None or pq.error and pq.last is None:
        return Eval("wait", reason=f"waiting: no quote ({pq.error if pq else 'not available'})")
    if state in ("pre", "post"):
        if not (o["order_type"] == "limit" or (o["order_type"] == "stop_limit" and o.get("triggered"))):
            return Eval("wait", reason="extended hours: only limit orders execute; waiting for the regular session")
        last = pq.pre_price if state == "pre" else pq.post_price
        lt = pq.pre_time if state == "pre" else pq.post_time
        if last is None:
            return Eval("wait", reason=f"waiting: no {state}-market price available")
    else:
        last, lt = pq.last, pq.last_time
    if last is None or lt is None:
        return Eval("wait", reason="waiting: quote has no price/timestamp")
    age = _age(now, lt)
    if age is not None and age > STALE_SECONDS:
        return Eval("wait", reason=f"waiting: last quote is {int(age // 60)}m{int(age % 60):02d}s old (stale > 2 min)")
    ba_age = _age(now, pq.ba_time)
    has_ba = bool(pq.bid and pq.ask and pq.ask >= pq.bid and ba_age is not None and ba_age <= STALE_SECONDS)
    buy = o["side"] in ("buy", "buy_to_cover")
    touch = (pq.ask if buy else pq.bid) if has_ba else last
    flag = None if has_ba else "filled at last — no bid/ask"
    ot = o["order_type"]
    updates: dict = {}

    def limit_check(limit: float) -> Eval:
        if buy and touch <= limit:
            return Eval("fill", price=min(limit, touch), note=flag, updates=updates)
        if not buy and touch >= limit:
            return Eval("fill", price=max(limit, touch), note=flag, updates=updates)
        side_px = "ask" if has_ba and buy else "bid" if has_ba else "last"
        return Eval("wait", reason=f"working: limit {limit:g} not reached ({side_px} {touch:g})", updates=updates)

    if ot == "market":
        return Eval("fill", price=touch, note=flag)
    if ot == "limit":
        return limit_check(o["limit_price"])
    if ot in ("stop", "stop_limit"):
        stop = o["stop_price"]
        hit = (last >= stop) if buy else (last <= stop)
        if ot == "stop_limit" and o.get("triggered"):
            return limit_check(o["limit_price"])
        if not hit:
            return Eval("wait", reason=f"working: stop {stop:g} not triggered (last {last:g})")
        if ot == "stop":
            return Eval("fill", price=touch, note="; ".join(x for x in (f"stop {stop:g} triggered at last {last:g}", flag) if x))
        updates["triggered"] = 1
        return limit_check(o["limit_price"])
    if ot == "trailing_stop":
        ref = o.get("trail_ref") or last
        ref = max(ref, last) if not buy else min(ref, last)
        if ref != o.get("trail_ref"):
            updates["trail_ref"] = ref
        if o.get("trail_percent"):
            stop = ref * (1 - o["trail_percent"] / 100) if not buy else ref * (1 + o["trail_percent"] / 100)
        else:
            stop = ref - o["trail_amount"] if not buy else ref + o["trail_amount"]
        hit = (last <= stop) if not buy else (last >= stop)
        if hit:
            return Eval("fill", price=touch, updates=updates,
                        note="; ".join(x for x in (f"trailing stop {stop:.4g} (ref {ref:g}) triggered at last {last:g}", flag) if x))
        return Eval("wait", reason=f"working: trailing stop at {stop:.4g} (ref {ref:g}, last {last:g})", updates=updates)
    return Eval("wait", reason=f"unknown order type {ot}")


# ================================================================== account maths
def fees_for(settings: dict, side: str, qty: float, price: float) -> tuple[float, float]:
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    commission = round(s["commission_per_trade"] + s["commission_per_share"] * qty, 2)
    fees = 0.0
    if s["reg_fees"] and side in ("sell", "sell_short"):
        sec = math.ceil(qty * price * s["sec_fee_rate"] * 100) / 100
        taf = min(round(qty * s["taf_per_share"], 2), s["taf_max"])
        fees = round(sec + taf, 2)
    return commission, fees


def valuation(acc: dict, positions: list[dict], quotes: dict[str, PQ], opt: dict | None = None) -> dict:
    """`opt`: option overlay from paper_options (values from cached marks + requirement)."""
    opt = opt or {"long_value": 0.0, "short_value": 0.0, "unpriced": [], "requirement": 0.0}
    lmv = smv = 0.0
    unpriced, rows = [], []
    for p in positions:
        q = quotes.get(p["symbol"])
        px = q.last if q else None
        row = {**p, "last": px, "quote_time": iso(q.last_time) if q and q.last_time else None,
               "quote_source": q.last_source if q else None, "freshness": q.last_freshness if q else None,
               "prev_close": q.prev_close if q else None}
        if px is None:
            unpriced.append(p["symbol"])
            row.update(market_value=None, unrealized=None, day_pnl=None)
        else:
            mv = p["qty"] * px
            row["market_value"] = mv
            row["unrealized"] = (px - p["avg_cost"]) * p["qty"]
            if p["qty"] > 0:
                lmv += mv
            else:
                smv += -mv
        rows.append(row)
    cash = acc["cash"]
    margin = acc["account_type"] == "margin"
    unpriced = unpriced + list(opt["unpriced"])
    olv, osv, oreq = opt["long_value"], opt["short_value"], opt["requirement"]
    equity = None if unpriced else cash + lmv - smv + olv - osv
    out = {"cash": cash, "long_value": lmv, "short_value": smv, "equity": equity, "unpriced": unpriced, "positions": rows,
           "option_long_value": olv, "option_short_value": osv, "option_requirement": oreq,
           "equity_reason": f"no quote for {', '.join(unpriced)}" if unpriced else None}
    if margin:
        init_req = INIT_MARGIN * (lmv + smv) + oreq
        maint = MAINT_LONG * lmv + MAINT_SHORT * smv + oreq
        # long options have no loan value: they don't add buying power
        out.update(initial_requirement=init_req, maintenance_requirement=maint,
                   buying_power=None if equity is None else max(0.0, (equity - olv - init_req) / INIT_MARGIN),
                   margin_call=None if equity is None else equity - olv < maint)
    else:
        out.update(initial_requirement=None, maintenance_requirement=None, buying_power=max(0.0, cash - oreq), margin_call=False,
                   reserved_for_options=oreq)
    if equity is not None:
        for r in rows:
            r["pct_of_account"] = (abs(r["market_value"]) / equity * 100) if r["market_value"] is not None and equity else None
    return out


def check_trade(acc: dict, pos_qty: float, side: str, qty: float, price: float, val: dict, commission: float, fees: float) -> list[str]:
    """Errors that would make the broker reject this trade right now."""
    errs = []
    margin = acc["account_type"] == "margin"
    if side == "buy" and pos_qty < 0:
        errs.append(f"you are short {abs(pos_qty):g} shares — use BUY TO COVER")
    if side == "sell" and (pos_qty <= 0 or qty > pos_qty + 1e-9):
        errs.append(f"sell quantity {qty:g} exceeds long position ({max(pos_qty, 0):g})")
    if side == "sell_short":
        if not margin:
            errs.append("short selling requires a margin account")
        if pos_qty > 0:
            errs.append(f"you are long {pos_qty:g} shares — SELL them first")
    if side == "buy_to_cover" and (pos_qty >= 0 or qty > -pos_qty + 1e-9):
        errs.append(f"cover quantity {qty:g} exceeds short position ({max(-pos_qty, 0):g})")
    if errs or side in ("sell", "buy_to_cover"):
        return errs
    notional = qty * price
    if not margin:
        need = notional + commission + fees
        avail = acc["cash"] - (val.get("option_requirement") or 0.0)
        if need > avail + 1e-6:
            errs.append(f"insufficient cash: need ${need:,.2f}, have ${avail:,.2f}"
                        + (" after cash reserved for option positions" if val.get("option_requirement") else ""))
        return errs
    if val.get("equity") is None:
        errs.append(f"cannot verify buying power — {val.get('equity_reason')}")
        return errs
    lmv, smv = val["long_value"], val["short_value"]
    if side == "buy":
        lmv += notional
    else:
        smv += notional
    equity_after = val["equity"] - (val.get("option_long_value") or 0.0) - commission - fees
    need = INIT_MARGIN * (lmv + smv) + (val.get("option_requirement") or 0.0)
    if equity_after < need - 1e-6:
        errs.append(f"insufficient buying power: Reg T requires equity ${need:,.2f} after the trade, you would have ${equity_after:,.2f}")
    return errs


# ================================================================== accounts
async def ensure_default_account() -> None:
    row = await get_db().fetchone("SELECT COUNT(*) AS n FROM paper_accounts")
    if row and row["n"] == 0:
        await create_account("Paper", 100_000.0, "cash")


async def create_account(name: str, starting_cash: float, account_type: str) -> int:
    name = (name or "").strip()[:40]
    if not name:
        raise OrderError("account name required")
    if account_type not in ("cash", "margin"):
        raise OrderError("account type must be cash or margin")
    if not (0 < starting_cash <= 1e9):
        raise OrderError("starting cash must be between $1 and $1,000,000,000")
    db = get_db()
    if await db.fetchone("SELECT id FROM paper_accounts WHERE name=?", (name,)):
        raise OrderError(f"an account named {name!r} already exists")
    aid = await db.execute("INSERT INTO paper_accounts(name, account_type, starting_cash, cash, settings) VALUES(?,?,?,?,?)",
                           (name, account_type, starting_cash, starting_cash, json.dumps(DEFAULT_SETTINGS)))
    await db.execute("INSERT INTO paper_events(account_id, kind, amount, details) VALUES(?,?,?,?)",
                     (aid, "deposit", starting_cash, json.dumps({"note": "starting cash"})))
    await _snapshot(aid, starting_cash, starting_cash, True, utcnow())
    return aid


async def get_account(aid: int) -> dict:
    row = await get_db().fetchone("SELECT * FROM paper_accounts WHERE id=?", (aid,))
    if not row:
        raise OrderError(f"paper account {aid} not found")
    row["settings"] = {**DEFAULT_SETTINGS, **json.loads(row["settings"] or "{}")}
    return row


async def list_accounts() -> list[dict]:
    rows = await get_db().fetchall("SELECT id, name, account_type, starting_cash, cash, created FROM paper_accounts ORDER BY id")
    return rows


async def update_account(aid: int, account_type: str | None, settings: dict | None, name: str | None) -> None:
    acc = await get_account(aid)
    db = get_db()
    if account_type and account_type != acc["account_type"]:
        if account_type not in ("cash", "margin"):
            raise OrderError("account type must be cash or margin")
        if account_type == "cash":
            short = await db.fetchone("SELECT symbol FROM paper_positions WHERE account_id=? AND qty<0", (aid,))
            if short:
                raise OrderError(f"close the short position in {short['symbol']} before switching to a cash account")
            if acc["cash"] < 0:
                raise OrderError("cash balance is negative (margin loan) — deposit or sell before switching to cash")
            from .paper_options import option_positions, overlay_for_account
            ov = overlay_for_account("cash", await option_positions(aid), await positions(aid))
            if ov["errors"]:
                raise OrderError("close these option positions before switching to a cash account: " + "; ".join(ov["errors"]))
        await db.execute("UPDATE paper_accounts SET account_type=? WHERE id=?", (account_type, aid))
    if settings:
        s = acc["settings"]
        for k, v in settings.items():
            if k not in DEFAULT_SETTINGS:
                continue
            if isinstance(DEFAULT_SETTINGS[k], bool):
                s[k] = bool(v)
            else:
                f = float(v)
                if f < 0 or not math.isfinite(f):
                    raise OrderError(f"{k} must be ≥ 0")
                s[k] = f
        await db.execute("UPDATE paper_accounts SET settings=? WHERE id=?", (json.dumps(s), aid))
    if name:
        await db.execute("UPDATE paper_accounts SET name=? WHERE id=?", (name.strip()[:40], aid))


async def reset_account(aid: int, starting_cash: float | None = None) -> None:
    acc = await get_account(aid)
    cash = starting_cash if starting_cash and starting_cash > 0 else acc["starting_cash"]
    async with get_db().tx() as c:
        for t in ("paper_positions", "paper_orders", "paper_fills", "paper_events", "paper_journal", "paper_equity",
                  "paper_option_positions", "paper_combo_orders"):
            await c.execute(f"DELETE FROM {t} WHERE account_id=?", (aid,))
        await c.execute("UPDATE paper_accounts SET cash=?, starting_cash=?, created=unixepoch() WHERE id=?", (cash, cash, aid))
        await c.execute("INSERT INTO paper_events(account_id, kind, amount, details) VALUES(?,?,?,?)",
                        (aid, "reset", cash, json.dumps({"note": "account reset"})))
    await _snapshot(aid, cash, cash, True, utcnow())


async def delete_account(aid: int) -> None:
    async with get_db().tx() as c:
        for t in ("paper_positions", "paper_orders", "paper_fills", "paper_events", "paper_journal", "paper_equity",
                  "paper_option_positions", "paper_combo_orders"):
            await c.execute(f"DELETE FROM {t} WHERE account_id=?", (aid,))
        await c.execute("DELETE FROM paper_accounts WHERE id=?", (aid,))


async def positions(aid: int) -> list[dict]:
    return await get_db().fetchall("SELECT symbol, qty, avg_cost, opened FROM paper_positions WHERE account_id=? ORDER BY symbol", (aid,))


async def _pos_qty(aid: int, symbol: str) -> float:
    r = await get_db().fetchone("SELECT qty FROM paper_positions WHERE account_id=? AND symbol=?", (aid, symbol))
    return r["qty"] if r else 0.0


# ================================================================== orders
def _clean_order(o: dict) -> dict:
    side, ot, tif = o.get("side"), o.get("order_type", "market"), (o.get("tif") or "DAY").upper()
    if side not in SIDES:
        raise OrderError(f"side must be one of {', '.join(SIDES)}")
    if ot not in TYPES:
        raise OrderError(f"order type must be one of {', '.join(TYPES)}")
    if tif not in ("DAY", "GTC"):
        raise OrderError("time in force must be DAY or GTC")
    out = {"symbol": o["symbol"], "side": side, "order_type": ot, "tif": tif, "extended": bool(o.get("extended"))}
    for k in ("qty", "amount", "limit_price", "stop_price", "trail_amount", "trail_percent"):
        v = o.get(k)
        if v in (None, ""):
            out[k] = None
            continue
        f = float(v)
        if not math.isfinite(f) or f <= 0:
            raise OrderError(f"{k.replace('_', ' ')} must be a positive number")
        out[k] = f
    if out["qty"] is None and out["amount"] is None:
        raise OrderError("enter a quantity or a dollar amount")
    if out["qty"] is not None and abs(out["qty"] - round(out["qty"])) > 1e-9:
        raise OrderError("whole shares only (fractional shares are not simulated)")
    if ot in ("limit", "stop_limit") and not out["limit_price"]:
        raise OrderError("limit price required")
    if ot in ("stop", "stop_limit") and not out["stop_price"]:
        raise OrderError("stop price required")
    if ot == "trailing_stop":
        if bool(out["trail_amount"]) == bool(out["trail_percent"]):
            raise OrderError("trailing stop needs either a $ trail amount or a % trail (not both)")
        if out["trail_percent"] and out["trail_percent"] >= 100:
            raise OrderError("trail % must be below 100")
        if side not in ("sell", "buy_to_cover"):
            raise OrderError("trailing stops are exit orders: use SELL or BUY TO COVER")
    if out["extended"] and ot != "limit":
        raise OrderError("extended-hours orders must be LIMIT orders")
    bracket = o.get("bracket") or {}
    tp, sl = bracket.get("take_profit"), bracket.get("stop_loss")
    out["bracket"] = None
    if tp or sl:
        if side not in ("buy", "sell_short"):
            raise OrderError("brackets attach to opening orders (BUY or SELL SHORT)")
        tp = float(tp) if tp else None
        sl = float(sl) if sl else None
        if (tp is not None and tp <= 0) or (sl is not None and sl <= 0):
            raise OrderError("bracket prices must be positive")
        if tp and sl and ((side == "buy" and not sl < tp) or (side == "sell_short" and not tp < sl)):
            raise OrderError("bracket: stop-loss must be below take-profit for a long (above for a short)")
        out["bracket"] = {"take_profit": tp, "stop_loss": sl}
    return out


async def preview(aid: int, order: dict, now: datetime | None = None) -> dict:
    now = now or utcnow()
    acc = await get_account(aid)
    o = _clean_order(order)
    pos = await positions(aid)
    syms = sorted({o["symbol"], *(p["symbol"] for p in pos)})
    quotes = await get_quotes(syms)
    pq = quotes.get(o["symbol"])
    from .paper_options import option_positions, overlay_for_account
    opt_rows = await option_positions(aid)
    val = valuation(acc, pos, quotes, opt=overlay_for_account(acc["account_type"], opt_rows, pos) if opt_rows else None)
    buy = o["side"] in ("buy", "buy_to_cover")
    warnings, errors = [], []
    est_price, price_basis = None, None
    if pq and pq.bid and pq.ask:
        est_price, price_basis = (pq.ask, "ask") if buy else (pq.bid, "bid")
        mid = (pq.bid + pq.ask) / 2
        if mid and (pq.ask - pq.bid) / mid > 0.003:
            warnings.append(f"Wide spread: bid {pq.bid:g} / ask {pq.ask:g} ({(pq.ask - pq.bid) / mid * 100:.2f}%). "
                            "Yahoo's bid/ask may be a single venue, not the NBBO — consider a limit order")
    elif pq and pq.last is not None:
        est_price, price_basis = pq.last, "last (no bid/ask available)"
        warnings.append("No bid/ask available — a market order would fill at the last trade price")
    if o["order_type"] in ("limit", "stop_limit"):
        est_price = o["limit_price"] if est_price is None else (min(est_price, o["limit_price"]) if buy else max(est_price, o["limit_price"]))
        price_basis = f"{price_basis or 'quote'}, capped by limit"
    elif o["order_type"] == "stop" and est_price is not None:
        price_basis = f"{price_basis}; stop orders fill at market once triggered (may differ)"
    if est_price is None:
        errors.append(f"No quote available for {o['symbol']}: {pq.error if pq else 'unknown symbol'}")
    qty = o["qty"]
    if qty is None and est_price:
        qty = math.floor(o["amount"] / est_price)
        if qty < 1:
            errors.append(f"${o['amount']:,.2f} buys less than one share at {est_price:,.2f}")
    state = session_state(now)
    if state == "closed" or (state in ("pre", "post") and not o["extended"]):
        warnings.append(f"Market is {'closed' if state == 'closed' else state + '-market'} — order will queue until the next regular session ({session_date_for(now, o['extended'])})")
    if pq and pq.last_time and state == "regular" and (now - pq.last_time).total_seconds() > STALE_SECONDS:
        warnings.append("Latest quote is older than 2 minutes — the order will wait for a fresh quote")
    commission = fees = None
    est_total = bp_after = None
    if qty and est_price:
        commission, fees = fees_for(acc["settings"], o["side"], qty, est_price)
        pos_qty = await _pos_qty(aid, o["symbol"])
        errors += check_trade(acc, pos_qty, o["side"], qty, est_price, val, commission, fees)
        sign = 1 if buy else -1
        est_total = sign * qty * est_price + commission + fees
        if val["buying_power"] is not None and o["side"] in ("buy", "sell_short"):
            bp_after = val["buying_power"] - (qty * est_price if acc["account_type"] == "cash" else qty * est_price) - commission - fees
    if o["side"] == "sell_short":
        warnings.append("Short sale: borrow availability and borrow fees are not simulated")
    return {"symbol": o["symbol"], "side": o["side"], "qty": qty, "est_price": est_price, "price_basis": price_basis,
            "commission": commission, "fees": fees, "est_total": est_total, "buying_power": val["buying_power"],
            "buying_power_after": bp_after, "equity": val["equity"], "warnings": warnings, "errors": errors,
            "session": state, "quote": pq.snapshot() if pq else None, "simulated": True}


async def submit(aid: int, order: dict, now: datetime | None = None) -> dict:
    now = now or utcnow()
    pv = await preview(aid, order, now)
    if pv["errors"]:
        raise OrderError("; ".join(pv["errors"]))
    o = _clean_order(order)
    qty = o["qty"] or pv["qty"]
    sess = session_date_for(now, o["extended"])
    trail_ref = (pv["quote"] or {}).get("last") if o["order_type"] == "trailing_stop" else None
    db = get_db()
    async with db.tx() as c:
        cur = await c.execute(
            "INSERT INTO paper_orders(account_id, symbol, side, qty, order_type, limit_price, stop_price, trail_amount, "
            "trail_percent, trail_ref, tif, session_date, status, reason, role, extended) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, o["symbol"], o["side"], qty, o["order_type"], o["limit_price"], o["stop_price"], o["trail_amount"],
             o["trail_percent"], trail_ref, o["tif"], sess, "working", "submitted", "entry" if o["bracket"] else None, int(o["extended"])))
        oid = cur.lastrowid
        if o["bracket"]:
            exit_side = "sell" if o["side"] == "buy" else "buy_to_cover"
            if o["bracket"]["take_profit"]:
                await c.execute(
                    "INSERT INTO paper_orders(account_id, symbol, side, qty, order_type, limit_price, tif, status, reason, parent_id, role) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, o["symbol"], exit_side, qty, "limit", o["bracket"]["take_profit"], "GTC", "pending_parent",
                     "activates when the entry fills", oid, "take_profit"))
            if o["bracket"]["stop_loss"]:
                await c.execute(
                    "INSERT INTO paper_orders(account_id, symbol, side, qty, order_type, stop_price, tif, status, reason, parent_id, role) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, o["symbol"], exit_side, qty, "stop", o["bracket"]["stop_loss"], "GTC", "pending_parent",
                     "activates when the entry fills", oid, "stop_loss"))
    await engine.refresh_symbols()
    await engine.process(now=now)
    return await get_order(oid)


async def get_order(oid: int) -> dict:
    r = await get_db().fetchone("SELECT * FROM paper_orders WHERE id=?", (oid,))
    if not r:
        raise OrderError(f"order {oid} not found")
    return r


async def cancel_order(oid: int, reason: str = "cancelled by user") -> None:
    o = await get_order(oid)
    if o["status"] not in ("working", "pending_parent"):
        raise OrderError(f"order is {o['status']} — nothing to cancel")
    async with get_db().tx() as c:
        await c.execute("UPDATE paper_orders SET status='cancelled', reason=?, updated=unixepoch() WHERE id=?", (reason, oid))
        await c.execute("UPDATE paper_orders SET status='cancelled', reason='parent order cancelled', updated=unixepoch() "
                        "WHERE parent_id=? AND status='pending_parent'", (oid,))
    await engine.refresh_symbols()


async def modify_order(oid: int, changes: dict) -> dict:
    o = await get_order(oid)
    if o["status"] not in ("working", "pending_parent"):
        raise OrderError(f"order is {o['status']} — it can no longer be modified")
    merged = {**o, **{k: v for k, v in changes.items() if k in ("qty", "limit_price", "stop_price", "trail_amount", "trail_percent")}}
    _clean_order({**merged, "bracket": None, "amount": None})
    await get_db().execute(
        "UPDATE paper_orders SET qty=?, limit_price=?, stop_price=?, trail_amount=?, trail_percent=?, reason='modified', updated=unixepoch() WHERE id=?",
        (merged["qty"], merged["limit_price"], merged["stop_price"], merged["trail_amount"], merged["trail_percent"], oid))
    await engine.process()
    return await get_order(oid)


# ================================================================== fills
async def apply_fill(o: dict, price: float, pq: PQ, note: str | None, now: datetime) -> dict | None:
    db = get_db()
    async with db.tx() as c:
        cur = await c.execute("SELECT * FROM paper_orders WHERE id=?", (o["id"],))
        cur_o = dict(await cur.fetchone())
        if cur_o["status"] != "working":
            return None
        cur = await c.execute("SELECT * FROM paper_accounts WHERE id=?", (o["account_id"],))
        acc = dict(await cur.fetchone())
        acc["settings"] = {**DEFAULT_SETTINGS, **json.loads(acc["settings"] or "{}")}
        cur = await c.execute("SELECT symbol, qty, avg_cost, opened FROM paper_positions WHERE account_id=?", (o["account_id"],))
        pos = [dict(r) for r in await cur.fetchall()]
        posmap = {p["symbol"]: p for p in pos}
        p = posmap.get(o["symbol"])
        pos_qty = p["qty"] if p else 0.0
        qty = cur_o["qty"]
        side = cur_o["side"]
        commission, fees = fees_for(acc["settings"], side, qty, price)
        cur = await c.execute("SELECT * FROM paper_option_positions WHERE account_id=?", (o["account_id"],))
        opt_rows = [dict(r) for r in await cur.fetchall()]
        from .paper_options import overlay_for_account
        val = valuation(acc, pos, _quotes_cache or {o["symbol"]: pq}, opt=overlay_for_account(acc["account_type"], opt_rows, pos) if opt_rows else None)
        errs = check_trade(acc, pos_qty, side, qty, price, val, commission, fees)
        if errs:
            await c.execute("UPDATE paper_orders SET status='rejected', reason=?, updated=unixepoch() WHERE id=?", ("; ".join(errs), o["id"]))
            await c.execute("UPDATE paper_orders SET status='cancelled', reason='parent order rejected' WHERE parent_id=? AND status='pending_parent'", (o["id"],))
            return {"rejected": True, "reason": "; ".join(errs), "order_id": o["id"], "symbol": o["symbol"], "account_id": o["account_id"]}
        realized = None
        cash = acc["cash"]
        if side in ("buy", "buy_to_cover"):
            cash -= qty * price + commission + fees
        else:
            cash += qty * price - commission - fees
        if side == "buy":
            new_qty = pos_qty + qty
            avg = ((p["avg_cost"] * pos_qty if p else 0) + qty * price) / new_qty
        elif side == "sell_short":
            new_qty = pos_qty - qty
            avg = ((p["avg_cost"] * -pos_qty if p else 0) + qty * price) / -new_qty
        elif side == "sell":
            realized = (price - p["avg_cost"]) * qty
            new_qty, avg = pos_qty - qty, p["avg_cost"]
        else:
            realized = (p["avg_cost"] - price) * qty
            new_qty, avg = pos_qty + qty, p["avg_cost"]
        if abs(new_qty) < 1e-9:
            await c.execute("DELETE FROM paper_positions WHERE account_id=? AND symbol=?", (o["account_id"], o["symbol"]))
        elif p:
            await c.execute("UPDATE paper_positions SET qty=?, avg_cost=? WHERE account_id=? AND symbol=?", (new_qty, avg, o["account_id"], o["symbol"]))
        else:
            await c.execute("INSERT INTO paper_positions(account_id, symbol, qty, avg_cost, opened) VALUES(?,?,?,?,?)",
                            (o["account_id"], o["symbol"], new_qty, avg, now.timestamp()))
        await c.execute("UPDATE paper_accounts SET cash=? WHERE id=?", (cash, o["account_id"]))
        ts = now.timestamp()
        cur = await c.execute(
            "INSERT INTO paper_fills(order_id, account_id, symbol, side, qty, price, commission, fees, realized, quote, note, filled_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (o["id"], o["account_id"], o["symbol"], side, qty, price, commission, fees, realized, json.dumps(pq.snapshot()), note, ts))
        fid = cur.lastrowid
        await c.execute("UPDATE paper_orders SET status='filled', fill_price=?, filled_at=?, reason=?, updated=unixepoch() WHERE id=?",
                        (price, ts, note or "filled", o["id"]))
        if cur_o["role"] == "entry":
            await c.execute("UPDATE paper_orders SET status='working', oco_group=?, session_date=?, reason='bracket leg active (OCO)', "
                            "updated=unixepoch() WHERE parent_id=? AND status='pending_parent'",
                            (o["id"], session_date_for(now, False), o["id"]))
        if cur_o["oco_group"]:
            await c.execute("UPDATE paper_orders SET status='cancelled', reason='OCO: other bracket leg filled', updated=unixepoch() "
                            "WHERE oco_group=? AND id<>? AND status='working'", (cur_o["oco_group"], o["id"]))
    return {"id": fid, "order_id": o["id"], "account_id": o["account_id"], "account": acc["name"], "symbol": o["symbol"], "side": side,
            "qty": qty, "price": price, "commission": commission, "fees": fees, "realized": realized, "note": note,
            "filled_at": iso(now), "quote": pq.snapshot()}


_quotes_cache: dict[str, PQ] | None = None


# ================================================================== engine
class PaperEngine:
    """Runs on every live-hub poll (≈5 s): expires DAY orders, evaluates working orders against fresh quotes,
    snapshots equity, flags margin calls and processes dividends/splits."""

    def __init__(self) -> None:
        self.broadcast = None
        self._lock = asyncio.Lock()
        self._symbols: set[str] = set()
        self._last_snapshot = 0.0
        self._last_corp = 0.0
        self._margin_flagged: set[int] = set()

    def symbols(self) -> set[str]:
        return self._symbols

    async def refresh_symbols(self) -> None:
        rows = await get_db().fetchall("SELECT DISTINCT symbol FROM paper_orders WHERE status='working' "
                                       "UNION SELECT DISTINCT symbol FROM paper_positions")
        self._symbols = {r["symbol"] for r in rows}

    async def __call__(self, _quotes: dict) -> None:
        await self.process()

    async def _notify(self, payload: dict) -> None:
        if payload.get("type") == "paper_fill":
            try:
                from .alerting import alert_engine
                await alert_engine.on_paper_fill(payload["fill"])
            except Exception:
                log.exception("paper fill alert hook failed")
        if self.broadcast:
            try:
                await self.broadcast(payload)
            except Exception:
                log.exception("paper broadcast failed")

    async def process(self, now: datetime | None = None) -> list[dict]:
        global _quotes_cache
        now = now or utcnow()
        fills: list[dict] = []
        async with self._lock:
            db = get_db()
            orders = await db.fetchall("SELECT * FROM paper_orders WHERE status='working' ORDER BY created, id")
            live = []
            for o in orders:
                if o["tif"] == "DAY" and o["session_date"] and now >= session_end(o["session_date"], bool(o["extended"])):
                    await db.execute("UPDATE paper_orders SET status='expired', reason=?, updated=unixepoch() WHERE id=?",
                                     (f"DAY order expired at the end of the {o['session_date']} session", o["id"]))
                    await db.execute("UPDATE paper_orders SET status='cancelled', reason='parent order expired' WHERE parent_id=? AND status='pending_parent'", (o["id"],))
                else:
                    live.append(o)
            pos_syms = {r["symbol"] for r in await db.fetchall("SELECT DISTINCT symbol FROM paper_positions")}
            syms = sorted({o["symbol"] for o in live} | pos_syms)
            try:
                quotes = await get_quotes(syms) if syms else {}
            except Exception as e:  # quote outage: orders keep working
                log.warning("paper quotes unavailable: %s", e)
                quotes = {}
            _quotes_cache = quotes
            state = session_state(now)
            for o in live:
                cur = await db.fetchone("SELECT status FROM paper_orders WHERE id=?", (o["id"],))
                if not cur or cur["status"] != "working":
                    continue  # e.g. cancelled by OCO earlier in this pass
                ev = evaluate(o, quotes.get(o["symbol"]), now, state)
                if ev.updates:
                    sets = ", ".join(f"{k}=?" for k in ev.updates)
                    await db.execute(f"UPDATE paper_orders SET {sets} WHERE id=? AND status='working'", (*ev.updates.values(), o["id"]))
                    o.update(ev.updates)
                if ev.action == "fill":
                    res = await apply_fill(o, ev.price, quotes[o["symbol"]], ev.note, now)
                    if res and res.get("rejected"):
                        await self._notify({"type": "paper_fill", "fill": res})
                    elif res:
                        fills.append(res)
                        await self._notify({"type": "paper_fill", "fill": res})
                elif ev.reason and ev.reason != o["reason"]:
                    await db.execute("UPDATE paper_orders SET reason=? WHERE id=? AND status='working'", (ev.reason, o["id"]))
            from .paper_options import engine as opt_engine
            try:
                for res in await opt_engine.process(now):
                    if not res.get("rejected"):
                        fills.append(res)
                    await self._notify({"type": "paper_fill", "fill": res})
            except Exception:
                log.exception("paper options engine failed")
            if fills or now.timestamp() - self._last_snapshot >= 60:
                self._last_snapshot = now.timestamp()
                await self._snapshots_and_margin(quotes, now)
            if now.timestamp() - self._last_corp >= 1800:
                self._last_corp = now.timestamp()
                try:
                    await process_corporate_actions(now)
                except Exception:
                    log.exception("corporate actions failed")
        await self.refresh_symbols()
        return fills

    async def _snapshots_and_margin(self, quotes: dict[str, PQ], now: datetime) -> None:
        for acc in await get_db().fetchall("SELECT * FROM paper_accounts"):
            acc["settings"] = {**DEFAULT_SETTINGS, **json.loads(acc["settings"] or "{}")}
            pos = await positions(acc["id"])
            from .paper_options import option_positions, overlay_for_account
            opt_rows = await option_positions(acc["id"])
            val = valuation(acc, pos, quotes, opt=overlay_for_account(acc["account_type"], opt_rows, pos) if opt_rows else None)
            if val["equity"] is not None:
                await _snapshot(acc["id"], val["equity"], acc["cash"], True, now)
            if val.get("margin_call"):
                if acc["id"] not in self._margin_flagged:
                    self._margin_flagged.add(acc["id"])
                    await self._notify({"type": "paper_fill", "fill": {"margin_call": True, "account": acc["name"], "account_id": acc["id"],
                                        "equity": val["equity"], "maintenance": val["maintenance_requirement"]}})
                if acc["settings"]["auto_liquidate"]:
                    await self._liquidate(acc["id"], pos, now)
            else:
                self._margin_flagged.discard(acc["id"])

    async def _liquidate(self, aid: int, pos: list[dict], now: datetime) -> None:
        db = get_db()
        for p in pos:
            open_exit = await db.fetchone("SELECT id FROM paper_orders WHERE account_id=? AND symbol=? AND status='working' AND role='liquidation'",
                                          (aid, p["symbol"]))
            if open_exit:
                continue
            side = "sell" if p["qty"] > 0 else "buy_to_cover"
            await db.execute("INSERT INTO paper_orders(account_id, symbol, side, qty, order_type, tif, session_date, status, reason, role) "
                             "VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (aid, p["symbol"], side, abs(p["qty"]), "market", "GTC", session_date_for(now, False), "working",
                              "auto-liquidation: margin call", "liquidation"))


engine = PaperEngine()


async def _snapshot(aid: int, equity: float, cash: float, complete: bool, now: datetime) -> None:
    day = now.astimezone(NYZ).date().isoformat()
    await get_db().execute(
        "INSERT INTO paper_equity(account_id, day, equity, cash, complete, at) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(account_id, day) DO UPDATE SET equity=excluded.equity, cash=excluded.cash, complete=excluded.complete, at=excluded.at",
        (aid, day, equity, cash, int(complete), now.timestamp()))


# ================================================================== corporate actions
async def _dividends(symbol: str) -> list[dict]:
    async def fmp():
        s = await P.fmp.dividends(symbol)
        from ..core.models import Sourced
        return Sourced([{"ex_date": r.get("date"), "pay_date": r.get("paymentDate") or None, "amount": r.get("dividend") or r.get("adjDividend"),
                         "source": "FMP"} for r in s.data if r.get("date")], s.meta)

    async def yahoo():
        s = await P.yahoo.dividends(symbol)
        from ..core.models import Sourced
        return Sourced([{"ex_date": r["date"], "pay_date": None, "amount": r["amount"], "source": "Yahoo (yfinance)"} for r in s.data], s.meta)

    try:
        s = await fetch(f"paper:div:{symbol}", 12 * 3600, [("FMP", fmp), ("Yahoo (yfinance)", yahoo)], f"dividends {symbol}")
        return s.data
    except DataUnavailable:
        return []


async def _splits(symbol: str) -> list[dict]:
    try:
        s = await fetch(f"paper:split:{symbol}", 12 * 3600, [("Yahoo (yfinance)", lambda: P.yahoo.splits(symbol))], f"splits {symbol}")
        return s.data
    except DataUnavailable:
        return []


async def _qty_at(aid: int, symbol: str, current: float, start_ts: float) -> float:
    """Shares held at `start_ts`, reconstructed by undoing fills since then."""
    rows = await get_db().fetchall("SELECT side, qty FROM paper_fills WHERE account_id=? AND symbol=? AND filled_at>=?", (aid, symbol, start_ts))
    q = current
    for r in rows:
        q -= r["qty"] if r["side"] in ("buy", "buy_to_cover") else -r["qty"]
    return q


async def process_corporate_actions(now: datetime) -> None:
    db = get_db()
    today = now.astimezone(NYZ).date()
    for p in await db.fetchall("SELECT * FROM paper_positions"):
        aid, sym = p["account_id"], p["symbol"]
        opened = datetime.fromtimestamp(p["opened"], tz=timezone.utc)
        for sp in await _splits(sym):
            d = date.fromisoformat(sp["date"])
            start = datetime.combine(d, dtime(0, 0), tzinfo=NYZ)
            if not (opened < start and d <= today):
                continue
            key = f"split:{aid}:{sym}:{sp['date']}"
            if await db.fetchone("SELECT id FROM paper_events WHERE ref_key=?", (key,)):
                continue
            r = sp["ratio"]
            async with db.tx() as c:
                await c.execute("UPDATE paper_positions SET qty=qty*?, avg_cost=avg_cost/? WHERE account_id=? AND symbol=?", (r, r, aid, sym))
                await c.execute("UPDATE paper_orders SET qty=qty*?, limit_price=limit_price/?, stop_price=stop_price/?, trail_amount=trail_amount/?, "
                                "trail_ref=trail_ref/? WHERE account_id=? AND symbol=? AND status IN ('working','pending_parent')",
                                (r, r, r, r, r, aid, sym))
                await c.execute("INSERT INTO paper_events(account_id, kind, symbol, amount, details, ref_key, effective) VALUES(?,?,?,?,?,?,?)",
                                (aid, "split", sym, 0, json.dumps({"ratio": r, "source": "Yahoo (yfinance)",
                                 "note": f"{r:g}-for-1 split: shares ×{r:g}, cost basis ÷{r:g}; open orders adjusted"}), key, sp["date"]))
        p = await db.fetchone("SELECT * FROM paper_positions WHERE account_id=? AND symbol=?", (aid, sym)) or p
        for dv in await _dividends(sym):
            ex = date.fromisoformat(dv["ex_date"][:10])
            ex_start = datetime.combine(ex, dtime(0, 0), tzinfo=NYZ)
            if not (opened < ex_start and ex <= today) or not dv.get("amount"):
                continue
            key = f"div:{aid}:{sym}:{ex.isoformat()}"
            if await db.fetchone("SELECT id FROM paper_events WHERE ref_key=?", (key,)):
                continue
            held = await _qty_at(aid, sym, p["qty"], ex_start.timestamp())
            if abs(held) < 1e-9:
                continue
            amount = held * float(dv["amount"])  # shorts owe the dividend (negative)
            pay = dv.get("pay_date")
            note = (f"{'paid' if held > 0 else 'charged (short position)'} {abs(held):g} sh × {dv['amount']} ex {ex.isoformat()}"
                    + ("" if pay else " — pay date unavailable from source, credited on ex-date"))
            await db.execute("INSERT INTO paper_events(account_id, kind, symbol, amount, status, details, ref_key, effective) VALUES(?,?,?,?,?,?,?,?)",
                             (aid, "dividend", sym, amount, "pending", json.dumps({"ex_date": ex.isoformat(), "pay_date": pay, "per_share": dv["amount"],
                              "shares": held, "source": dv["source"], "note": note}), key, (pay or ex.isoformat())[:10]))
    # credit everything that is due
    for ev in await db.fetchall("SELECT * FROM paper_events WHERE status='pending' AND kind='dividend' AND effective<=?", (today.isoformat(),)):
        async with db.tx() as c:
            await c.execute("UPDATE paper_accounts SET cash=cash+? WHERE id=?", (ev["amount"], ev["account_id"]))
            await c.execute("UPDATE paper_events SET status='done', at=unixepoch() WHERE id=?", (ev["id"],))


# ================================================================== views
async def account_view(aid: int) -> dict:
    acc = await get_account(aid)
    pos = await positions(aid)
    db = get_db()
    working = await db.fetchall("SELECT * FROM paper_orders WHERE account_id=? AND status IN ('working','pending_parent') ORDER BY created DESC, id DESC", (aid,))
    syms = sorted({p["symbol"] for p in pos} | {o["symbol"] for o in working})
    quotes = await get_quotes(syms) if syms else {}
    from . import paper_options as PO
    opt_rows = await PO.option_positions(aid)
    ov = PO.overlay_for_account(acc["account_type"], opt_rows, pos)
    val = valuation(acc, pos, quotes, opt=ov)
    today = utcnow().astimezone(NYZ).date().isoformat()
    prev = await db.fetchone("SELECT equity FROM paper_equity WHERE account_id=? AND day<? ORDER BY day DESC LIMIT 1", (aid, today))
    base = prev["equity"] if prev else acc["starting_cash"]
    for r in val["positions"]:
        q = quotes.get(r["symbol"])
        opened_today = datetime.fromtimestamp(r["opened"], tz=timezone.utc).astimezone(NYZ).date().isoformat() == today
        if r["last"] is not None and q and q.prev_close and not opened_today:
            r["day_pnl"] = (r["last"] - q.prev_close) * r["qty"]
        elif r["last"] is not None and opened_today:
            r["day_pnl"] = (r["last"] - r["avg_cost"]) * r["qty"]
    return {
        "account": {k: acc[k] for k in ("id", "name", "account_type", "starting_cash", "cash", "created")},
        "settings": acc["settings"], **{k: v for k, v in val.items() if k != "positions"},
        "positions": val["positions"],
        "day_pnl": None if val["equity"] is None else val["equity"] - base,
        "day_pnl_basis": "vs previous session's closing equity snapshot" if prev else "vs starting cash (account opened today)",
        "total_pnl": None if val["equity"] is None else val["equity"] - acc["starting_cash"],
        "working": working, "session": session_state(utcnow()),
        "option_positions": ov["rows"], "option_requirement_detail": ov["details"], "option_errors": ov["errors"],
        "combos_working": [c for c in await PO.combos(aid, 50) if c["status"] == "working"],
        "option_rules": PO.__doc__.split("Rules (shown to the user as well):")[1].strip(),
        "quotes": {s: q.snapshot() for s, q in quotes.items()},
        "rules": __doc__.split("Rules (shown to the user as well):")[1].strip(),
        "simulated": True,
    }


async def orders(aid: int, limit: int = 500) -> list[dict]:
    return await get_db().fetchall("SELECT * FROM paper_orders WHERE account_id=? ORDER BY created DESC, id DESC LIMIT ?", (aid, limit))


async def fills(aid: int, limit: int = 1000) -> list[dict]:
    rows = await get_db().fetchall("SELECT * FROM paper_fills WHERE account_id=? ORDER BY filled_at DESC, id DESC LIMIT ?", (aid, limit))
    for r in rows:
        r["quote"] = json.loads(r["quote"])
        r["filled_at"] = iso(datetime.fromtimestamp(r["filled_at"], tz=timezone.utc))
    return rows


async def events(aid: int) -> list[dict]:
    rows = await get_db().fetchall("SELECT * FROM paper_events WHERE account_id=? ORDER BY at DESC, id DESC", (aid,))
    for r in rows:
        r["details"] = json.loads(r["details"] or "{}")
    return rows


async def journal(aid: int) -> list[dict]:
    return await get_db().fetchall("SELECT * FROM paper_journal WHERE account_id=? ORDER BY at DESC, id DESC", (aid,))


async def add_journal(aid: int, note: str, fill_id: int | None, symbol: str | None) -> int:
    note = (note or "").strip()
    if not note:
        raise OrderError("journal note is empty")
    return await get_db().execute("INSERT INTO paper_journal(account_id, fill_id, symbol, note) VALUES(?,?,?,?)",
                                  (aid, fill_id, symbol, note[:4000]))


async def delete_journal(jid: int) -> None:
    await get_db().execute("DELETE FROM paper_journal WHERE id=?", (jid,))


async def history(aid: int) -> dict:
    acc = await get_account(aid)
    snaps = await get_db().fetchall("SELECT day, equity, cash FROM paper_equity WHERE account_id=? ORDER BY day", (aid,))
    spy_err = None
    spy: dict[str, float] = {}
    try:
        from .tools import daily_closes
        spy = await daily_closes("SPY")
    except DataUnavailable as e:
        spy_err = e.reason
    days = sorted(spy)
    created_day = datetime.fromtimestamp(acc["created"], tz=timezone.utc).astimezone(NYZ).date().isoformat()
    before = [d for d in days if d < created_day]
    base_spy = spy[before[-1]] if before else None          # SPY close before the account opened
    base_eq = acc["starting_cash"]
    out = []
    for s in snaps:
        prior = [d for d in days if d <= s["day"]]
        sc = spy[prior[-1]] if prior else None
        out.append({"day": s["day"], "equity": s["equity"], "cash": s["cash"],
                    "equity_index": s["equity"] / base_eq * 100 if base_eq else None,
                    "spy_close": sc, "spy_day": prior[-1] if prior else None,
                    "spy_index": sc / base_spy * 100 if sc and base_spy else None})
    last = out[-1] if out else None
    summary = {"start_day": created_day, "starting_cash": base_eq, "spy_base_day": before[-1] if before else None, "spy_base": base_spy,
               "account_return_pct": (last["equity"] / base_eq - 1) * 100 if last and base_eq else None,
               "spy_return_pct": (last["spy_close"] / base_spy - 1) * 100 if last and last["spy_close"] and base_spy else None,
               "spy_as_of": last["spy_day"] if last else None}
    return {"account": acc["name"], "points": out, "summary": summary, "spy_error": spy_err,
            "note": "Account index = equity ÷ starting cash × 100 (equity snapshot taken while the terminal runs, last value per day). "
                    "SPY index = SPY daily close on or before each day ÷ SPY close before the account opened × 100. Computed.",
            "simulated": True}
