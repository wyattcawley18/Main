"""EARN: earnings deep-dive. Report history (EPS / revenue actual vs estimate), the stock's real price
reaction to each report using the correct session (before open vs after close), and the options-implied
move for the next report. Everything computed here is labelled "computed" with its inputs."""
from __future__ import annotations

import asyncio
import statistics
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from ..core.cache import TTL, fetch
from ..core.markets import exchange_for
from ..core.models import DataUnavailable, Sourced, utcnow
from ..providers.registry import P
from .quotes import get_quote
from .tools import daily_closes, option_expirations

NY = ZoneInfo("America/New_York")
OPEN, CLOSE = dtime(9, 30), dtime(16, 0)
TIMING_LABEL = {"BMO": "before market open", "AMC": "after market close", "DMH": "during market hours", None: "time not announced"}
QUOTE_MAX_AGE_DAYS = 3   # an ATM option with no trade for longer than this is treated as stale


# ------------------------------------------------------------------ pure helpers (unit-tested)
def timing_of(when: str | None) -> str | None:
    """Classify an announcement timestamp (ISO, US/Eastern) as BMO / AMC / DMH, or None if the time is unknown."""
    if not when or "T" not in when:
        return None
    t = datetime.fromisoformat(when)
    if t.tzinfo:
        t = t.astimezone(NY)
    tt = t.time()
    if tt == dtime(0, 0):
        return None            # Yahoo uses midnight when no time has been announced
    if tt < OPEN:
        return "BMO"
    if tt >= CLOSE:
        return "AMC"
    return "DMH"


def finnhub_timing(hour: str | None) -> str | None:
    return {"bmo": "BMO", "amc": "AMC", "dmh": "DMH"}.get((hour or "").lower())


def reaction(closes: dict[str, float], report_date: str, timing: str | None) -> dict:
    """Close before the report -> close after it, using the session the market could react in.
    BMO / during hours: previous trading day's close -> report day's close.
    AMC: report day's close -> next trading day's close."""
    if timing is None:
        return {"move_pct": None, "why": "announcement time unknown, so the reaction session can't be chosen"}
    days = sorted(closes)
    if not days or report_date < days[0]:
        return {"move_pct": None, "why": "no price history that far back"}
    if timing in ("BMO", "DMH"):
        before = next((d for d in reversed(days) if d < report_date), None)
        after = report_date if report_date in closes else None
    else:
        before = report_date if report_date in closes else None
        after = next((d for d in days if d > report_date), None)
    if before is None or after is None:
        return {"move_pct": None, "why": "no trading-day close on one side of the report yet" if after is None else "no close before the report"}
    pct = (closes[after] / closes[before] - 1) * 100
    return {"move_pct": pct, "before_date": before, "after_date": after, "before_close": closes[before], "after_close": closes[after]}


def move_stats(moves: list[float]) -> dict:
    a = [abs(m) for m in moves]
    return {"n": len(a), "avg_abs": statistics.fmean(a) if a else None, "median_abs": statistics.median(a) if a else None,
            "up": sum(1 for m in moves if m > 0), "down": sum(1 for m in moves if m < 0)}


def reaction_day(report: date, timing: str | None) -> date:
    """First session that can price the report (AMC -> next weekday; holidays are handled by choosing the expiry >= this day)."""
    if timing == "AMC":
        d = report + timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        return d
    return report


def pick_expiry(expirations: list[str], report: date, timing: str | None) -> str | None:
    rd = reaction_day(report, timing).isoformat()
    return next((e for e in sorted(expirations) if e >= rd), None)


def implied_move(calls: list[dict], puts: list[dict], spot: float, now: datetime) -> dict:
    """(ATM call mid + ATM put mid) / spot, at the strike closest to spot that has a two-sided market on both sides."""
    cm = {c["strike"]: c for c in calls}
    pm = {p["strike"]: p for p in puts}
    strikes = sorted(set(cm) & set(pm), key=lambda k: (abs(k - spot), k))
    if not strikes:
        return {"pct": None, "why": "no strike listed for both calls and puts"}
    k = strikes[0]
    c, p = cm[k], pm[k]
    for side, q in (("call", c), ("put", p)):
        if not q.get("bid") or not q.get("ask") or q["bid"] <= 0 or q["ask"] <= 0:
            return {"pct": None, "strike": k, "call": c, "put": p,
                    "why": f"ATM {side} at {k:g} has no two-sided quote (bid/ask missing — market closed or illiquid)"}
        if q["ask"] < q["bid"]:
            return {"pct": None, "strike": k, "call": c, "put": p, "why": f"ATM {side} quote is crossed (ask < bid)"}
    lts = [datetime.fromisoformat(x["last_trade"]) for x in (c, p) if x.get("last_trade")]
    newest = max(lts) if lts else None
    if newest is None or (now - newest).total_seconds() > QUOTE_MAX_AGE_DAYS * 86400:
        return {"pct": None, "strike": k, "call": c, "put": p,
                "why": f"ATM options at {k:g} have not traded for over {QUOTE_MAX_AGE_DAYS} days — quotes treated as stale"}
    cmid, pmid = (c["bid"] + c["ask"]) / 2, (p["bid"] + p["ask"]) / 2
    return {"pct": (cmid + pmid) / spot * 100, "strike": k, "call_mid": cmid, "put_mid": pmid, "call": c, "put": p,
            "last_trade": newest.isoformat()}


# ------------------------------------------------------------------ data
async def _safe(coro):
    try:
        return await coro
    except DataUnavailable as e:
        return e


def _near(a: str, b: str, days: int = 4) -> bool:
    try:
        return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days) <= days
    except ValueError:
        return False


async def earnings(symbol: str) -> dict:
    T = TTL["estimates"]
    today = date.today()
    ydates, fh_cal, fmp_earn, fh_surp, closes, quote = await asyncio.gather(
        _safe(fetch(f"yh:earndates:{symbol}", T, [("Yahoo (yfinance)", lambda: P.yahoo.earnings_dates(symbol, 16))], "earnings dates")),
        _safe(fetch(f"fh:earncal:{symbol}", TTL["calendar"], [("Finnhub", lambda: P.finnhub.earnings_calendar_symbol(
            symbol, (today - timedelta(days=400)).isoformat(), (today + timedelta(days=200)).isoformat()))], "earnings calendar")),
        _safe(fetch(f"fmp:earn:{symbol}", T, [("FMP", lambda: P.fmp.earnings(symbol))], "earnings history")),
        _safe(fetch(f"fh:earn:{symbol}", T, [("Finnhub", lambda: P.finnhub.earnings_surprises(symbol))], "earnings surprises")),
        _safe(daily_closes(symbol, "5Y")),
        _safe(get_quote(symbol)),
    )
    sources = [ydates, fh_cal, fmp_earn, fh_surp]
    if all(isinstance(x, DataUnavailable) for x in sources):
        raise DataUnavailable(f"earnings for {symbol}", [a for x in sources for a in x.attempts])

    # --- merge reports by date: Yahoo gives 12+ dates with times; FMP/Finnhub add revenue and timing
    reports: list[dict] = []
    if isinstance(ydates, Sourced):
        for r in ydates.data:
            reports.append({"date": r["when"][:10], "when": r["when"], "timing": timing_of(r["when"]), "timing_src": "Yahoo",
                            "eps_est": r["eps_est"], "eps_actual": r["eps_actual"], "surprise_pct": r["surprise_pct"],
                            "rev_est": None, "rev_actual": None, "src": ["Yahoo"]})

    def merge(d: str, **kw):
        tgt = next((r for r in reports if _near(r["date"], d)), None)
        if tgt is None:
            tgt = {"date": d, "when": None, "timing": None, "timing_src": None, "eps_est": None, "eps_actual": None,
                   "surprise_pct": None, "rev_est": None, "rev_actual": None, "src": []}
            reports.append(tgt)
        src = kw.pop("_src")
        for k, v in kw.items():
            if v is not None and tgt.get(k) is None:
                tgt[k] = v
        if src not in tgt["src"]:
            tgt["src"].append(src)
        return tgt

    if isinstance(fh_cal, Sourced):
        for r in fh_cal.data:
            t = merge(r["date"], _src="Finnhub", eps_est=r.get("epsEstimate"), eps_actual=r.get("epsActual"),
                      rev_est=r.get("revenueEstimate"), rev_actual=r.get("revenueActual"))
            ft = finnhub_timing(r.get("hour"))
            if ft and t["timing"] is None:
                t["timing"], t["timing_src"] = ft, "Finnhub"
    if isinstance(fmp_earn, Sourced):
        for r in fmp_earn.data:
            if r.get("date"):
                merge(r["date"], _src="FMP", eps_est=r.get("epsEstimated"), eps_actual=r.get("epsActual"),
                      rev_est=r.get("revenueEstimated"), rev_actual=r.get("revenueActual"))
    for r in reports:
        if r["surprise_pct"] is None and r["eps_actual"] is not None and r["eps_est"]:
            r["surprise_pct"] = (r["eps_actual"] - r["eps_est"]) / abs(r["eps_est"]) * 100
            r["surprise_computed"] = True
        r["rev_surprise_pct"] = ((r["rev_actual"] / r["rev_est"] - 1) * 100) if r["rev_actual"] and r["rev_est"] else None
    # rows with no numbers at all (e.g. stale calendar entries for funds) carry no information
    reports = [r for r in reports if any(r.get(k) is not None for k in ("eps_est", "eps_actual", "rev_est", "rev_actual"))]
    reports.sort(key=lambda r: r["date"], reverse=True)

    past = [r for r in reports if r["date"] <= today.isoformat() and (r["eps_actual"] is not None or r["date"] < today.isoformat())][:12]
    upcoming = sorted([r for r in reports if r["date"] >= today.isoformat() and r["eps_actual"] is None], key=lambda r: r["date"])
    if not past and not upcoming:
        raise DataUnavailable(f"earnings for {symbol}", [a for x in sources if isinstance(x, DataUnavailable) for a in x.attempts]
                              or [{"provider": "all", "kind": "not_found", "reason": f"no earnings reports for {symbol} (funds and indices have none)"}])
    nxt = upcoming[0] if upcoming else None
    # sources that disagree on the next date are shown, not silently resolved
    alternatives = [{"date": r["date"], "timing": r["timing"], "src": r["src"]} for r in upcoming[1:]
                    if (date.fromisoformat(r["date"]) - date.fromisoformat(nxt["date"])).days < 75] if nxt else []

    # --- price reaction per past report
    cl = closes if isinstance(closes, dict) else {}
    for r in past:
        r.update(reaction(cl, r["date"], r["timing"]) if cl else {"move_pct": None, "why": f"no price history ({closes.reason})"})
    moves = [r["move_pct"] for r in past if r.get("move_pct") is not None]

    implied = await _implied(symbol, nxt, quote) if nxt else {"pct": None, "why": "no upcoming report date"}
    metas = {name: x.meta.to_dict() for name, x in (("yahoo", ydates), ("finnhub_calendar", fh_cal), ("fmp", fmp_earn))
             if isinstance(x, Sourced)}
    errors = {name: x.reason for name, x in (("Yahoo", ydates), ("Finnhub calendar", fh_cal), ("FMP", fmp_earn), ("Finnhub", fh_surp))
              if isinstance(x, DataUnavailable)}
    return {"symbol": symbol, "next": nxt, "next_timing_label": TIMING_LABEL.get(nxt["timing"]) if nxt else None,
            "next_conflict": ("Sources disagree on the next report date: " + "; ".join(
                [f"{nxt['date']} ({'/'.join(nxt['src'])})"] + [f"{a['date']} ({'/'.join(a['src'])})" for a in alternatives])) if alternatives else None,
            "reports": past, "stats": move_stats(moves), "implied": implied, "metas": metas, "errors": errors,
            "price_source": "daily closes (FMP, Yahoo fallback; split-adjusted)",
            "notes": ["Move = close before the report → close after it. Before-open and during-hours reports react the same day; "
                      "after-close reports react the next trading day.",
                      "Revenue estimates/actuals exist on the free plans only for the most recent reports (FMP: 5, Finnhub: last and next).",
                      "Implied move = (ATM call mid + ATM put mid) ÷ spot for the first expiration that includes the reaction day. "
                      "It is the market's priced move, not a forecast."]}


async def _implied(symbol: str, nxt: dict, quote) -> dict:
    if not isinstance(quote, Sourced) or not quote.data.get("last"):
        return {"pct": None, "why": "no current price for the underlying"}
    spot = quote.data["last"]
    if nxt["timing"] is None:
        return {"pct": None, "why": "announcement time unknown — can't tell which expiration covers the reaction day"}
    try:
        exps = (await option_expirations(symbol))["expirations"]
    except DataUnavailable as e:
        return {"pct": None, "why": f"no listed options ({e.reason})"}
    exp = pick_expiry(exps, date.fromisoformat(nxt["date"]), nxt["timing"])
    if not exp:
        return {"pct": None, "why": f"no listed expiration on or after the reaction day ({reaction_day(date.fromisoformat(nxt['date']), nxt['timing'])})"}
    try:
        ch = await fetch(f"opt:{symbol}:{exp}", TTL["options"], [("Yahoo (yfinance)", lambda: P.yahoo.option_chain(symbol, exp))],
                         f"option chain {symbol} {exp}", swr=600)
    except DataUnavailable as e:
        return {"pct": None, "expiry": exp, "why": f"option chain unavailable ({e.reason})"}
    if ch.meta.stale:
        return {"pct": None, "expiry": exp, "why": "option provider down — only an old cached chain is available (stale)"}
    res = implied_move(ch.data["calls"], ch.data["puts"], spot, utcnow())
    session = exchange_for(symbol).status(utcnow())
    rd = reaction_day(date.fromisoformat(nxt["date"]), nxt["timing"])
    gap = (date.fromisoformat(exp) - rd).days
    warn = (f"The first listed expiration ({exp}) is {gap} days after the reaction day ({rd}), so this straddle also prices "
            f"{gap} days of ordinary movement — treat it as an upper bound for the earnings move.") if gap > 7 else None
    return {**res, "expiry": exp, "reaction_day": rd.isoformat(), "days_after_reaction": gap, "warning": warn, "spot": spot, "spot_meta": quote.meta.to_dict(), "chain_meta": ch.meta.to_dict(),
            "market_open": bool(session.get("open")),
            "formula": "(ATM call mid + ATM put mid) ÷ spot; mid = (bid + ask) ÷ 2"}
