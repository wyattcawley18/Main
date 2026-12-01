"""Phase 4 tools: SCR (screener), OPT (options + Greeks), PORT (portfolio), ALRT (alerts), CORR."""
from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..core.cache import TTL, fetch
from ..core.db import get_db
from ..core.models import DataUnavailable, NotFound, Sourced, iso, utcnow
from ..providers.registry import P
from .blackscholes import greeks
from .history import get_history
from .quotes import batch_quotes, get_quote

log = logging.getLogger("atlas.tools")

# ================================================================== SCR
SCREEN_KEYS = {"market_cap_min", "market_cap_max", "price_min", "price_max", "pe_min", "pe_max", "pb_min", "pb_max",
               "div_yield_min", "div_yield_max", "rev_growth_min", "rev_growth_max", "net_margin_min", "roe_min",
               "beta_min", "beta_max", "avg_vol_min", "chg_pct_min", "chg_pct_max", "sector", "exchange"}
SORTS = {"market_cap": "intradaymarketcap", "change": "percentchange", "volume": "dayvolume", "pe": "peratio.lasttwelvemonths",
         "yield": "forward_dividend_yield", "price": "intradayprice"}
SECTORS = ["Basic Materials", "Communication Services", "Consumer Cyclical", "Consumer Defensive", "Energy", "Financial Services",
           "Healthcare", "Industrials", "Real Estate", "Technology", "Utilities"]
EXCHANGES = {"NMS": "Nasdaq GS", "NGM": "Nasdaq GM", "NCM": "Nasdaq CM", "NYQ": "NYSE", "ASE": "NYSE American", "PCX": "NYSE Arca", "BTS": "Cboe BZX"}


def clean_criteria(c: dict) -> dict:
    out = {}
    for k, v in (c or {}).items():
        if k not in SCREEN_KEYS or v in (None, "", []):
            continue
        if k == "sector":
            if v not in SECTORS:
                raise ValueError(f"unknown sector {v!r}")
            out[k] = v
        elif k == "exchange":
            vals = v if isinstance(v, list) else [v]
            if any(x not in EXCHANGES for x in vals):
                raise ValueError("unknown exchange code")
            out[k] = vals
        else:
            out[k] = float(v)
    return out


async def screen(criteria: dict, sort: str = "market_cap", asc: bool = False, limit: int = 100) -> dict:
    c = clean_criteria(criteria)
    field = SORTS.get(sort, "intradaymarketcap")
    key = "scr:" + json.dumps({"c": c, "s": field, "a": asc, "l": limit}, sort_keys=True)
    s = await fetch(key, 300, [("Yahoo (yfinance)", lambda: P.yahoo.equity_screen(c, min(limit, 250), field, asc))], "equity screen")
    return {"criteria": c, **s.data, "meta": s.meta.to_dict(), "engine": "Yahoo equity screener (server-side; FMP's screener is paid-only)"}


async def list_screens() -> list[dict]:
    rows = await get_db().fetchall("SELECT name, payload, updated FROM screens ORDER BY name")
    return [{"name": r["name"], **json.loads(r["payload"]), "updated": r["updated"]} for r in rows]


async def save_screen(name: str, criteria: dict, sort: str, asc: bool) -> None:
    name = name.strip()[:60]
    if not name:
        raise ValueError("screen name required")
    payload = json.dumps({"criteria": clean_criteria(criteria), "sort": sort, "asc": asc})
    await get_db().execute("INSERT INTO screens(name,payload,updated) VALUES(?,?,unixepoch()) "
                           "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload, updated=excluded.updated", (name, payload))


async def delete_screen(name: str) -> None:
    await get_db().execute("DELETE FROM screens WHERE name=?", (name,))


# ================================================================== rates helper
async def risk_free(years: float) -> tuple[float | None, str]:
    """Treasury par yield interpolated at `years` (decimal), with a description of where it came from."""
    from .monitors import curve
    from ..providers.treasury import TENORS
    try:
        c = await curve()
    except DataUnavailable as e:
        return None, f"Treasury curve unavailable ({e.reason})"
    pts = [(yrs, c["latest"]["yields"].get(lbl)) for lbl, yrs in TENORS]
    pts = [(x, y) for x, y in pts if y is not None]
    if not pts:
        return None, "Treasury curve empty"
    if years <= pts[0][0]:
        y = pts[0][1]
    elif years >= pts[-1][0]:
        y = pts[-1][1]
    else:
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if x0 <= years <= x1:
                y = y0 + (y1 - y0) * (years - x0) / (x1 - x0)
                break
    return y / 100, f"US Treasury par yield interpolated at {years:.3f}y ({c['latest']['date']})"


# ================================================================== OPT
NY = ZoneInfo("America/New_York")


async def option_expirations(symbol: str) -> dict:
    s = await fetch(f"opt:exp:{symbol}", 3600, [("Yahoo (yfinance)", lambda: P.yahoo.option_expirations(symbol))], f"option expirations {symbol}")
    return {"symbol": symbol, "expirations": s.data, "meta": s.meta.to_dict()}


async def option_chain(symbol: str, exp: str | None = None) -> dict:
    exps = (await option_expirations(symbol))["expirations"]
    exp = exp if exp in exps else exps[0]
    chain_t = fetch(f"opt:{symbol}:{exp}", TTL["options"], [("Yahoo (yfinance)", lambda: P.yahoo.option_chain(symbol, exp))], f"option chain {symbol} {exp}", swr=600)
    quote_t = get_quote(symbol)
    chain, quote = await asyncio.gather(chain_t, quote_t, return_exceptions=True)
    if isinstance(chain, Exception):
        raise chain
    spot = quote.data.get("last") if isinstance(quote, Sourced) else None
    expiry_dt = datetime.combine(date.fromisoformat(exp), dtime(16, 0), tzinfo=NY)
    T = max((expiry_dt - utcnow()).total_seconds(), 0) / (365 * 86400)
    r, r_src = await risk_free(max(T, 1 / 365))
    q, q_src = 0.0, "no dividend yield available — assumed 0"
    try:
        m = await fetch(f"fh:metric:{symbol}", TTL["metrics"], [("Finnhub", lambda: P.finnhub.metrics(symbol))], "metrics")
        dy = m.data.get("currentDividendYieldTTM")
        if dy is not None:
            q, q_src = dy / 100, "Finnhub TTM dividend yield"
    except DataUnavailable:
        pass

    def enrich(kind: str, rows: list[dict]) -> dict[float, dict]:
        out = {}
        for c in rows:
            iv = c.get("iv")
            g = None
            why = None
            if spot is None:
                why = "no underlying price"
            elif r is None:
                why = "no risk-free rate"
            elif T <= 0:
                why = "expired"
            elif not iv or iv < 0.005:
                why = "no usable implied volatility"
            else:
                g = greeks(kind, spot, c["strike"], T, r, iv, q)
            out[c["strike"]] = {**c, "greeks": g, "greeks_na": why, "mid": ((c["bid"] + c["ask"]) / 2) if c.get("bid") and c.get("ask") else None}
        return out

    calls, puts = enrich("call", chain.data["calls"]), enrich("put", chain.data["puts"])
    strikes = sorted(set(calls) | set(puts))
    return {
        "symbol": symbol, "expiration": exp, "expirations": exps, "days_to_expiry": T * 365,
        "spot": spot, "spot_meta": quote.meta.to_dict() if isinstance(quote, Sourced) else None,
        "rows": [{"strike": k, "call": calls.get(k), "put": puts.get(k)} for k in strikes],
        "model": {"name": "Black-Scholes-Merton (European)", "r": r, "r_source": r_src, "q": q, "q_source": q_src,
                  "T_years": T, "sigma": "per-contract implied volatility from Yahoo"},
        "meta": chain.meta.to_dict(),
    }


# ================================================================== history helpers (CORR / PORT)
async def daily_closes(symbol: str, span: str = "5Y") -> dict[str, float]:
    h = await get_history(symbol, span)
    out = {}
    for b in h.data["bars"]:
        d = b.get("d") or datetime.fromtimestamp(b["t"], tz=timezone.utc).date().isoformat()
        if b.get("c") is not None:
            out[d] = b["c"]
    return out


PERIOD_DAYS = {"3M": 92, "6M": 183, "1Y": 366, "3Y": 3 * 366, "5Y": 5 * 366}


def _pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return cov / math.sqrt(va * vb)


async def correlation(symbols: list[str], period: str = "1Y") -> dict:
    syms = list(dict.fromkeys(symbols))[:20]
    if len(syms) < 2:
        raise ValueError("give at least two tickers")
    cutoff = (date.today() - timedelta(days=PERIOD_DAYS.get(period, 366))).isoformat()
    res = await asyncio.gather(*(daily_closes(s) for s in syms), return_exceptions=True)
    series, errors = {}, {}
    for s, r in zip(syms, res):
        if isinstance(r, DataUnavailable):
            errors[s] = r.reason
        elif isinstance(r, Exception):
            errors[s] = str(r)
        else:
            series[s] = {d: v for d, v in r.items() if d >= cutoff}
    ok = [s for s in syms if s in series and len(series[s]) > 5]
    for s in syms:
        if s in series and s not in ok:
            errors[s] = "not enough history in period"
    common = sorted(set.intersection(*(set(series[s]) for s in ok))) if ok else []
    rets = {s: [math.log(series[s][b] / series[s][a]) for a, b in zip(common, common[1:]) if series[s][a] > 0] for s in ok}
    matrix = [[(1.0 if i == j else _pearson(rets[a], rets[b])) for j, b in enumerate(ok)] for i, a in enumerate(ok)]
    vols = {s: (_std(rets[s]) * math.sqrt(252) * 100 if len(rets[s]) > 2 else None) for s in ok}
    return {"symbols": ok, "matrix": matrix, "observations": max(len(common) - 1, 0), "start": common[0] if common else None,
            "end": common[-1] if common else None, "period": period, "ann_vol_pct": vols, "errors": errors,
            "method": "Pearson correlation of daily log returns on common trading days"}


def _std(x: list[float]) -> float:
    n = len(x)
    m = sum(x) / n
    return math.sqrt(sum((v - m) ** 2 for v in x) / (n - 1))


# ================================================================== PORT
async def positions(portfolio: str = "Main") -> list[dict]:
    return await get_db().fetchall("SELECT id, portfolio, symbol, qty, cost, opened FROM positions WHERE portfolio=? ORDER BY symbol, id", (portfolio,))


async def portfolios() -> list[str]:
    rows = await get_db().fetchall("SELECT DISTINCT portfolio FROM positions ORDER BY portfolio")
    names = [r["portfolio"] for r in rows]
    return names or ["Main"]


async def add_position(portfolio: str, symbol: str, qty: float, cost: float, opened: str | None) -> int:
    if qty == 0:
        raise ValueError("quantity must be non-zero")
    if cost < 0:
        raise ValueError("cost must be ≥ 0")
    return await get_db().execute("INSERT INTO positions(portfolio, symbol, qty, cost, opened) VALUES(?,?,?,?,?)",
                                  (portfolio.strip()[:40] or "Main", symbol, qty, cost, opened))


async def update_position(pid: int, qty: float | None, cost: float | None, opened: str | None) -> None:
    db = get_db()
    if qty is not None:
        await db.execute("UPDATE positions SET qty=? WHERE id=?", (qty, pid))
    if cost is not None:
        await db.execute("UPDATE positions SET cost=? WHERE id=?", (cost, pid))
    if opened is not None:
        await db.execute("UPDATE positions SET opened=? WHERE id=?", (opened or None, pid))


async def delete_position(pid: int) -> None:
    await get_db().execute("DELETE FROM positions WHERE id=?", (pid,))


async def _sector(symbol: str) -> str | None:
    try:
        s = await fetch(f"yh:info:{symbol}", TTL["metrics"], [("Yahoo (yfinance)", lambda: P.yahoo.info(symbol))], "quote summary")
    except DataUnavailable:
        return None
    d = s.data
    if d.get("quoteType") in ("ETF", "MUTUALFUND"):
        return f"Fund · {d.get('category') or 'ETF'}"
    return d.get("sector")


async def portfolio(portfolio: str = "Main") -> dict:
    pos = await positions(portfolio)
    syms = sorted({p["symbol"] for p in pos})
    quotes = await batch_quotes(syms) if syms else {}
    sectors = dict(zip(syms, await asyncio.gather(*(_sector(s) for s in syms)))) if syms else {}
    lots, by_sym = [], {}
    for p in pos:
        q = quotes.get(p["symbol"]) or {}
        d = q.get("data") or {}
        last, chg = d.get("last"), d.get("change")
        mv = p["qty"] * last if last is not None else None
        cost_total = p["qty"] * p["cost"]
        lot = {**p, "last": last, "change": chg, "change_pct": d.get("change_pct"), "meta": q.get("meta"),
               "quote_error": (q.get("error") or {}).get("reason"), "market_value": mv, "cost_basis": cost_total,
               "pnl": (mv - cost_total) if mv is not None else None,
               "pnl_pct": ((mv - cost_total) / abs(cost_total) * 100) if mv is not None and cost_total else None,
               "day_pnl": p["qty"] * chg if chg is not None else None, "sector": sectors.get(p["symbol"])}
        lots.append(lot)
        agg = by_sym.setdefault(p["symbol"], {"symbol": p["symbol"], "qty": 0.0, "cost_basis": 0.0, "market_value": 0.0, "day_pnl": 0.0,
                                              "priced": True, "sector": sectors.get(p["symbol"])})
        agg["qty"] += p["qty"]
        agg["cost_basis"] += cost_total
        if mv is None:
            agg["priced"] = False
        else:
            agg["market_value"] += mv
            agg["day_pnl"] += lot["day_pnl"] or 0
    priced = [a for a in by_sym.values() if a["priced"]]
    total_mv = sum(a["market_value"] for a in priced)
    for a in by_sym.values():
        a["weight"] = (a["market_value"] / total_mv * 100) if a["priced"] and total_mv else None
    sector_exp: dict[str, float] = {}
    for a in priced:
        k = a["sector"] or "Unknown"
        sector_exp[k] = sector_exp.get(k, 0) + a["market_value"]
    total_cost = sum(l["cost_basis"] for l in lots if l["market_value"] is not None)
    totals = {"market_value": total_mv, "cost_basis": total_cost, "pnl": total_mv - total_cost if lots else None,
              "pnl_pct": ((total_mv - total_cost) / abs(total_cost) * 100) if total_cost else None,
              "day_pnl": sum(l["day_pnl"] for l in lots if l["day_pnl"] is not None),
              "unpriced": [a["symbol"] for a in by_sym.values() if not a["priced"]]}
    prev_mv = total_mv - totals["day_pnl"]
    totals["day_pnl_pct"] = (totals["day_pnl"] / prev_mv * 100) if prev_mv else None
    return {"portfolio": portfolio, "portfolios": await portfolios(), "lots": lots, "holdings": list(by_sym.values()),
            "sectors": [{"sector": k, "value": v, "weight": v / total_mv * 100 if total_mv else None} for k, v in sorted(sector_exp.items(), key=lambda x: -x[1])],
            "totals": totals}


async def portfolio_risk(portfolio: str = "Main", period: str = "1Y", benchmark: str = "SPY") -> dict:
    """Backtest of CURRENT holdings (constant share counts) over `period` vs the benchmark."""
    pos = await positions(portfolio)
    qty: dict[str, float] = {}
    for p in pos:
        qty[p["symbol"]] = qty.get(p["symbol"], 0) + p["qty"]
    qty = {s: q for s, q in qty.items() if q}
    if not qty:
        raise ValueError("portfolio is empty")
    cutoff = (date.today() - timedelta(days=PERIOD_DAYS.get(period, 366))).isoformat()
    syms = list(qty) + ([benchmark] if benchmark not in qty else [])
    res = await asyncio.gather(*(daily_closes(s) for s in syms), return_exceptions=True)
    closes, missing = {}, {}
    for s, r in zip(syms, res):
        if isinstance(r, Exception):
            missing[s] = getattr(r, "reason", str(r))
        else:
            closes[s] = {d: v for d, v in r.items() if d >= cutoff}
    if benchmark not in closes:
        raise DataUnavailable(f"benchmark {benchmark} history", [{"provider": "history", "kind": "unavailable", "reason": missing.get(benchmark, "?")}])
    held = [s for s in qty if s in closes and closes[s]]
    if not held:
        raise DataUnavailable("portfolio history", [{"provider": "history", "kind": "unavailable", "reason": "; ".join(f"{k}: {v}" for k, v in missing.items())}])
    dates = sorted(set(closes[benchmark]).intersection(*(set(closes[s]) for s in held)))
    if len(dates) < 20:
        raise ValueError("not enough overlapping history to compute risk statistics")
    value = [sum(qty[s] * closes[s][d] for s in held) for d in dates]
    bench = [closes[benchmark][d] for d in dates]
    rp = [b / a - 1 for a, b in zip(value, value[1:])]
    rb = [b / a - 1 for a, b in zip(bench, bench[1:])]
    n = len(rp)
    mp, mb = sum(rp) / n, sum(rb) / n
    cov = sum((x - mp) * (y - mb) for x, y in zip(rp, rb)) / (n - 1)
    var_b = sum((y - mb) ** 2 for y in rb) / (n - 1)
    sd_p = _std(rp)
    rf, rf_src = await risk_free(0.25)
    rf_ = rf or 0.0
    ann_ret = (value[-1] / value[0]) ** (252 / n) - 1
    sharpe = ((mp * 252) - rf_) / (sd_p * math.sqrt(252)) if sd_p > 0 else None

    def max_dd(series):
        peak, dd, peak_d, trough_d, best = series[0], 0.0, dates[0], dates[0], (0.0, dates[0], dates[0])
        for d, v in zip(dates, series):
            if v > peak:
                peak, peak_d = v, d
            cur = v / peak - 1
            if cur < best[0]:
                best = (cur, peak_d, d)
        return {"max_drawdown_pct": best[0] * 100, "peak": best[1], "trough": best[2]}

    norm_p = [v / value[0] * 100 for v in value]
    norm_b = [v / bench[0] * 100 for v in bench]
    return {"portfolio": portfolio, "period": period, "benchmark": benchmark, "start": dates[0], "end": dates[-1], "observations": n,
            "beta": cov / var_b if var_b > 0 else None, "correlation": _pearson(rp, rb),
            "ann_return_pct": ann_ret * 100, "ann_vol_pct": sd_p * math.sqrt(252) * 100,
            "bench_ann_return_pct": ((bench[-1] / bench[0]) ** (252 / n) - 1) * 100, "bench_ann_vol_pct": _std(rb) * math.sqrt(252) * 100,
            "sharpe": sharpe, "risk_free": rf, "risk_free_source": rf_src if rf is not None else f"{rf_src}; Sharpe uses 0%",
            "drawdown": max_dd(value), "bench_drawdown": max_dd(bench), "excluded": missing,
            "curve": [{"date": d, "portfolio": p, "benchmark": b} for d, p, b in zip(dates, norm_p, norm_b)],
            "method": "Current share counts held constant over the period (hypothetical backtest); daily close data; "
                      "beta = cov(rp, rb)/var(rb); Sharpe = (annualised mean daily return − 3M T-bill) / annualised volatility"}


# ================================================================== ALRT
ALERT_KINDS = {"above": "Price ≥", "below": "Price ≤", "pct_up": "Day change ≥ +%", "pct_down": "Day change ≤ −%"}


class AlertEngine:
    """Evaluated on every quote poll by the live hub (only while the app is running)."""

    def __init__(self) -> None:
        self.active: list[dict] = []
        self.broadcast = None  # set by main: async fn(payload)

    async def reload(self) -> None:
        self.active = await get_db().fetchall("SELECT * FROM alerts WHERE active=1")

    def symbols(self) -> set[str]:
        return {a["symbol"] for a in self.active}

    async def __call__(self, quotes: dict[str, dict]) -> None:
        fired = []
        for a in list(self.active):
            q = (quotes.get(a["symbol"]) or {}).get("data") or {}
            last, pct = q.get("last"), q.get("change_pct")
            hit = ((a["kind"] == "above" and last is not None and last >= a["value"]) or
                   (a["kind"] == "below" and last is not None and last <= a["value"]) or
                   (a["kind"] == "pct_up" and pct is not None and pct >= a["value"]) or
                   (a["kind"] == "pct_down" and pct is not None and pct <= -abs(a["value"])))
            if hit:
                fired.append((a, last, pct, (quotes[a["symbol"]] or {}).get("meta")))
        for a, last, pct, meta in fired:
            await get_db().execute("UPDATE alerts SET active=0, triggered_at=unixepoch(), triggered_price=? WHERE id=?", (last, a["id"]))
            log.info("alert %s fired: %s %s %s (last %s)", a["id"], a["symbol"], a["kind"], a["value"], last)
            if self.broadcast:
                await self.broadcast({"type": "alert", "alert": {**a, "triggered_price": last, "change_pct": pct, "meta": meta,
                                                                  "triggered_at": iso(utcnow()), "label": ALERT_KINDS.get(a["kind"])}})
        if fired:
            await self.reload()


alert_engine = AlertEngine()


async def list_alerts() -> list[dict]:
    return await get_db().fetchall("SELECT * FROM alerts ORDER BY active DESC, COALESCE(triggered_at, created) DESC")


async def create_alert(symbol: str, kind: str, value: float, note: str | None) -> int:
    if kind not in ALERT_KINDS:
        raise ValueError(f"kind must be one of {', '.join(ALERT_KINDS)}")
    if not math.isfinite(value) or (kind in ("above", "below") and value <= 0):
        raise ValueError("value must be a positive number")
    try:
        await get_quote(symbol)
    except DataUnavailable as e:
        raise ValueError(f"cannot alert on {symbol}: {e.reason}")
    aid = await get_db().execute("INSERT INTO alerts(symbol, kind, op, value, note) VALUES(?,?,?,?,?)",
                                 (symbol, kind, ALERT_KINDS[kind], value, (note or "")[:200] or None))
    await alert_engine.reload()
    return aid


async def delete_alert(aid: int) -> None:
    await get_db().execute("DELETE FROM alerts WHERE id=?", (aid,))
    await alert_engine.reload()


async def rearm_alert(aid: int) -> None:
    await get_db().execute("UPDATE alerts SET active=1, triggered_at=NULL, triggered_price=NULL WHERE id=?", (aid,))
    await alert_engine.reload()
