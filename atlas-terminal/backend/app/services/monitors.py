"""Phase 3 market monitors: WM, MOV, HEAT, FX, CRV, CMDTY, CRYPTO, ECO, CAL."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from ..core.cache import TTL, fetch
from ..core.markets import exchange_for
from ..core.models import DataUnavailable, Meta, Sourced
from ..providers.registry import P
from .quotes import batch_quotes

# ------------------------------------------------------------------ WM
WORLD = {
    "Americas": [("^GSPC", "S&P 500", "US"), ("^DJI", "Dow Jones", "US"), ("^IXIC", "Nasdaq Composite", "US"),
                 ("^NDX", "Nasdaq-100", "US"), ("^RUT", "Russell 2000", "US"), ("^VIX", "VIX", "US"),
                 ("^GSPTSE", "S&P/TSX", "Canada"), ("^BVSP", "Ibovespa", "Brazil"), ("^MXX", "IPC", "Mexico")],
    "Europe": [("^STOXX50E", "Euro Stoxx 50", "Eurozone"), ("^FTSE", "FTSE 100", "UK"), ("^GDAXI", "DAX", "Germany"),
               ("^FCHI", "CAC 40", "France"), ("^IBEX", "IBEX 35", "Spain"), ("FTSEMIB.MI", "FTSE MIB", "Italy"),
               ("^AEX", "AEX", "Netherlands"), ("^SSMI", "SMI", "Switzerland")],
    "Asia/Pacific": [("^N225", "Nikkei 225", "Japan"), ("^HSI", "Hang Seng", "Hong Kong"), ("000001.SS", "SSE Composite", "China"),
                     ("^KS11", "KOSPI", "South Korea"), ("^TWII", "TAIEX", "Taiwan"), ("^AXJO", "S&P/ASX 200", "Australia"),
                     ("^BSESN", "Sensex", "India"), ("^STI", "Straits Times", "Singapore")],
}


async def world() -> dict:
    syms = [s for g in WORLD.values() for s, _, _ in g]
    q = await batch_quotes(syms)
    out = {}
    for region, items in WORLD.items():
        rows = []
        for sym, name, country in items:
            ex = exchange_for(sym)
            rows.append({"symbol": sym, "name": name, "country": country, "market_open": ex.is_open(),
                         "exchange_tz": ex.tz, **(q.get(sym) or {})})
        out[region] = rows
    return {"regions": out}


# ------------------------------------------------------------------ MOV
async def movers(source: str = "yahoo") -> dict:
    kinds = ("gainers", "losers", "active")
    if source == "fmp":
        chains = {k: [("FMP", lambda k=k: P.fmp.movers(k)), ("Yahoo (yfinance)", lambda k=k: P.yahoo.screen(k))] for k in kinds}
        ttl = 15 * 60  # FMP free = 250 calls/day
    else:
        chains = {k: [("Yahoo (yfinance)", lambda k=k: P.yahoo.screen(k)), ("FMP", lambda k=k: P.fmp.movers(k))] for k in kinds}
        ttl = TTL["movers"]
    res = await asyncio.gather(*(fetch(f"mov:{source}:{k}", ttl, chains[k], f"{k}", swr=ttl) for k in kinds), return_exceptions=True)
    out = {}
    for k, r in zip(kinds, res):
        if isinstance(r, Sourced):
            out[k] = r.to_dict()
        elif isinstance(r, DataUnavailable):
            out[k] = {"error": {"reason": r.reason, "attempts": r.attempts}}
        else:
            raise r
    if all("error" in v for v in out.values()):
        raise DataUnavailable("market movers", [a for v in out.values() for a in v["error"]["attempts"]])
    return {"source": source, **out}


# ------------------------------------------------------------------ HEAT
async def heatmap() -> dict:
    members = await fetch("sp500:members", TTL["fundamentals"], [("State Street SPDR holdings", P.ssga.sp500)], "S&P 500 constituents")
    tickers = [m["ticker"] for m in members.data]
    ysyms = [t.replace(".", "-") for t in tickers]           # BRK.B -> BRK-B for quotes
    quotes = await fetch("sp500:quotes", 60, [("Yahoo (yfinance)", lambda: _quotes_sourced(ysyms))], "S&P 500 quotes", swr=240)
    rows = []
    for m, ys in zip(members.data, ysyms):
        q = quotes.data.get(ys) or {}
        rows.append({"symbol": m["ticker"], "quote_symbol": ys, "name": m["name"], "sector": m["sector"] or "Unclassified",
                     "weight": m["weight"], "market_cap": q.get("market_cap"), "change_pct": q.get("change_pct"),
                     "last": q.get("last"), "as_of": q.get("as_of")})
    return {"members_meta": members.meta.to_dict(), "quotes_meta": quotes.meta.to_dict(), "rows": rows}


async def _quotes_sourced(symbols: list[str]) -> Sourced:
    got = await P.yahoo.quotes(symbols)
    if not got:
        from ..core.models import NotFound
        raise NotFound(P.yahoo.name, "no quotes returned")
    data = {s: {"market_cap": v.data.get("market_cap"), "change_pct": v.data.get("change_pct"), "last": v.data.get("last"),
                "as_of": v.meta.as_of} for s, v in got.items()}
    latest = max(got.values(), key=lambda v: v.meta.as_of or "").meta
    return Sourced(data, latest.with_(note=f"{len(got)}/{len(symbols)} symbols quoted"))


# ------------------------------------------------------------------ FX
FX_CCYS = ["USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD", "CNY", "HKD", "SEK", "NOK", "SGD", "MXN", "INR", "KRW"]
FX_LIVE = ["EURUSD=X", "USDJPY=X", "GBPUSD=X", "USDCHF=X", "USDCAD=X", "AUDUSD=X", "NZDUSD=X", "USDCNY=X"]


async def fx() -> dict:
    s = await fetch("fx:usd", TTL["fx"], [("Frankfurter (ECB)", lambda: P.fx.series("USD", FX_CCYS))], "FX reference rates")
    dates = s.data["dates"]
    last, prev = s.data["rates"][dates[-1]], (s.data["rates"][dates[-2]] if len(dates) > 1 else None)
    usd = {**last, "USD": 1.0}
    usd_prev = {**prev, "USD": 1.0} if prev else None
    ccys = [c for c in FX_CCYS if c in usd]
    matrix = []
    for base in ccys:
        row = []
        for quote in ccys:
            # units of `quote` per 1 `base`, crossed through the USD reference rates
            v = usd[quote] / usd[base]
            pv = (usd_prev[quote] / usd_prev[base]) if usd_prev and base in usd_prev and quote in usd_prev else None
            row.append({"rate": v, "chg_pct": ((v / pv - 1) * 100) if pv else None})
        matrix.append({"base": base, "cells": row})
    live = await batch_quotes(FX_LIVE)
    return {"currencies": ccys, "matrix": matrix, "date": dates[-1], "prev_date": dates[-2] if len(dates) > 1 else None,
            "meta": s.meta.to_dict(), "note": "Crosses computed from USD-based reference rates", "live": live}


# ------------------------------------------------------------------ CRV
async def curve() -> dict:
    y = date.today().year
    from ..providers.treasury import FRED_NAME, year_from_fred
    cur, prev = await asyncio.gather(
        fetch(f"ust:{y}", TTL["yield_curve"], [("U.S. Treasury", lambda: P.treasury.year(y)),
                                               (FRED_NAME, lambda: year_from_fred(P.fred, y))], f"yield curve {y}", swr=6 * 3600),
        fetch(f"ust:{y - 1}", 7 * 86400, [("U.S. Treasury", lambda: P.treasury.year(y - 1)),
                                          (FRED_NAME, lambda: year_from_fred(P.fred, y - 1))], f"yield curve {y - 1}"),
        return_exceptions=True)
    if isinstance(cur, Exception) and isinstance(prev, Exception):
        raise cur
    rows = (prev.data if isinstance(prev, Sourced) else []) + (cur.data if isinstance(cur, Sourced) else [])
    meta = (cur if isinstance(cur, Sourced) else prev).meta
    latest = rows[-1]
    d0 = date.fromisoformat(latest["date"])

    def on_or_before(days: int):
        target = (d0 - timedelta(days=days)).isoformat()
        cands = [r for r in rows if r["date"] <= target]
        return cands[-1] if cands else None

    overlays = {k: on_or_before(n) for k, n in (("1W", 7), ("1M", 30), ("1Y", 365))}
    spread = [{"date": r["date"], "value": round(r["yields"]["10 Yr"] - r["yields"]["2 Yr"], 4)}
              for r in rows if r["yields"].get("10 Yr") is not None and r["yields"].get("2 Yr") is not None]
    from ..providers.treasury import TENORS
    return {"tenors": [{"label": t, "years": yrs} for t, yrs in TENORS], "latest": latest, "previous": rows[-2] if len(rows) > 1 else None,
            "overlays": overlays,
            "spread_2s10s": spread, "meta": meta.to_dict(),
            "partial": "previous-year data unavailable" if isinstance(prev, Exception) else None}


# ------------------------------------------------------------------ CMDTY
CMDTY = {
    "Energy": [("CL=F", "WTI Crude", "FUTURE"), ("BZ=F", "Brent Crude", "FUTURE"), ("NG=F", "Natural Gas (Henry Hub)", "FUTURE"),
               ("RB=F", "RBOB Gasoline", "FUTURE"), ("HO=F", "Heating Oil", "FUTURE"),
               ("USO", "United States Oil Fund", "ETF PROXY"), ("BNO", "United States Brent Oil Fund", "ETF PROXY"),
               ("UNG", "United States Natural Gas Fund", "ETF PROXY")],
    "Metals": [("GC=F", "Gold", "FUTURE"), ("SI=F", "Silver", "FUTURE"), ("HG=F", "Copper", "FUTURE"), ("PL=F", "Platinum", "FUTURE"),
               ("PA=F", "Palladium", "FUTURE"), ("GLD", "SPDR Gold Shares", "ETF PROXY"), ("SLV", "iShares Silver Trust", "ETF PROXY"),
               ("CPER", "United States Copper Index Fund", "ETF PROXY")],
    "Agriculture": [("ZC=F", "Corn", "FUTURE"), ("ZW=F", "Wheat (SRW)", "FUTURE"), ("ZS=F", "Soybeans", "FUTURE"),
                    ("KC=F", "Coffee", "FUTURE"), ("SB=F", "Sugar #11", "FUTURE"), ("CT=F", "Cotton", "FUTURE"),
                    ("CC=F", "Cocoa", "FUTURE"), ("LE=F", "Live Cattle", "FUTURE"), ("DBA", "Invesco DB Agriculture", "ETF PROXY"),
                    ("CORN", "Teucrium Corn", "ETF PROXY"), ("WEAT", "Teucrium Wheat", "ETF PROXY"), ("SOYB", "Teucrium Soybean", "ETF PROXY")],
    "Broad": [("DBC", "Invesco DB Commodity Index", "ETF PROXY"), ("GSG", "iShares S&P GSCI Commodity", "ETF PROXY")],
}


async def commodities() -> dict:
    syms = [s for g in CMDTY.values() for s, _, _ in g]
    q = await batch_quotes(syms)
    return {"groups": {g: [{"symbol": s, "name": n, "type": t, **(q.get(s) or {})} for s, n, t in items] for g, items in CMDTY.items()},
            "note": "Futures = continuous front-month contract (Yahoo). ETF PROXY = exchange-traded fund tracking the commodity; "
                    "its price is the fund's share price, not the commodity price."}


# ------------------------------------------------------------------ CRYPTO
CRYPTO_FALLBACK = ["BTC-USD", "ETH-USD", "USDT-USD", "XRP-USD", "BNB-USD", "SOL-USD", "USDC-USD", "DOGE-USD", "TRX-USD", "ADA-USD",
                   "AVAX-USD", "LINK-USD", "XLM-USD", "SHIB-USD", "DOT-USD", "BCH-USD", "LTC-USD", "UNI-USD", "NEAR-USD", "ATOM-USD"]


async def _crypto_yahoo() -> Sourced:
    got = await P.yahoo.quotes(CRYPTO_FALLBACK)
    rows = []
    for s in CRYPTO_FALLBACK:
        v = got.get(s)
        if not v:
            continue
        d = v.data
        rows.append({"id": s, "symbol": s.replace("-USD", "").lower(), "name": (d.get("name") or s).replace(" USD", ""),
                     "current_price": d.get("last"), "market_cap": d.get("market_cap"), "total_volume": d.get("volume"),
                     "price_change_percentage_24h_in_currency": d.get("change_pct"), "high_24h": d.get("high"), "low_24h": d.get("low"),
                     "last_updated": v.meta.as_of})
    if not rows:
        from ..core.models import NotFound
        raise NotFound(P.yahoo.name, "no crypto quotes")
    rows.sort(key=lambda r: r["market_cap"] or 0, reverse=True)
    latest = max(got.values(), key=lambda v: v.meta.as_of or "").meta
    return Sourced(rows, latest.with_(note="Fallback: Yahoo crypto quotes for 20 large coins (CoinGecko unavailable)"))


async def crypto() -> dict:
    s = await fetch("crypto:top", TTL["crypto"], [("CoinGecko", lambda: P.coingecko.markets(100)), ("Yahoo (yfinance)", _crypto_yahoo)],
                    "crypto markets", swr=120)
    return s.to_dict()


# ------------------------------------------------------------------ ECO
ECO_SERIES = [
    ("Inflation", [("CPIAUCSL", "CPI, all items (SA)"), ("CPILFESL", "Core CPI (SA)"), ("PCEPI", "PCE price index"),
                   ("PCEPILFE", "Core PCE price index"), ("PPIFIS", "PPI final demand"), ("T5YIE", "5Y breakeven inflation")]),
    ("Growth", [("GDP", "Nominal GDP"), ("GDPC1", "Real GDP"), ("A191RL1Q225SBEA", "Real GDP growth (q/q SAAR)"),
                ("INDPRO", "Industrial production"), ("RSAFS", "Retail sales"), ("HOUST", "Housing starts")]),
    ("Labor", [("UNRATE", "Unemployment rate"), ("PAYEMS", "Nonfarm payrolls"), ("ICSA", "Initial jobless claims"),
               ("CES0500000003", "Avg hourly earnings"), ("CIVPART", "Labor force participation"), ("JTSJOL", "Job openings (JOLTS)")]),
    ("Rates & Money", [("FEDFUNDS", "Effective fed funds rate"), ("DFF", "Fed funds (daily)"), ("DGS2", "2Y Treasury"),
                       ("DGS10", "10Y Treasury"), ("T10Y2Y", "10Y–2Y spread"), ("MORTGAGE30US", "30Y mortgage rate"), ("M2SL", "M2 money stock"),
                       ("WALCL", "Fed balance sheet")]),
    ("Sentiment & Other", [("UMCSENT", "UMich consumer sentiment"), ("VIXCLS", "VIX (close)"), ("DTWEXBGS", "Trade-weighted USD"),
                           ("DCOILWTICO", "WTI crude (spot)"), ("BAMLH0A0HYM2", "High-yield OAS")]),
]
ECO_TITLES = {sid: title for _, items in ECO_SERIES for sid, title in items}
MAJOR_RELEASES = ("Consumer Price Index", "Employment Situation", "Gross Domestic Product", "Personal Income and Outlays",
                  "Producer Price Index", "Advance Monthly Sales for Retail", "Job Openings and Labor Turnover",
                  "Unemployment Insurance Weekly Claims", "Industrial Production", "New Residential Construction",
                  "Surveys of Consumers", "Durable Goods", "FOMC", "H.15 Selected Interest Rates", "Existing Home Sales",
                  "Pending Home Sales", "Construction Spending", "ISM", "Productivity and Costs", "Employment Cost Index")


async def eco_calendar(days_back: int = 7, days_fwd: int = 21) -> dict:
    start = (date.today() - timedelta(days=days_back)).isoformat()
    end = (date.today() + timedelta(days=days_fwd)).isoformat()
    s = await fetch(f"fred:rel:{start}:{end}", 6 * 3600, [("FRED", lambda: P.fred.release_dates(start, end))], "economic release calendar")
    rows = []
    for r in s.data:
        name = r.get("release_name") or ""
        rows.append({"date": r.get("date"), "release": name, "release_id": r.get("release_id"),
                     "major": any(k.lower() in name.lower() for k in MAJOR_RELEASES)})
    rows.sort(key=lambda r: (r["date"] or "", not r["major"], r["release"]))
    return {"rows": rows, "meta": s.meta.to_dict(), "today": date.today().isoformat()}


async def eco_series(series_id: str, years: int = 10) -> dict:
    start = (date.today() - timedelta(days=int(365.25 * years))).isoformat()
    obs = await fetch(f"fred:obs:{series_id}:{years}", TTL["macro"], [
        ("FRED", lambda: P.fred.observations(series_id, start)),
        ("FRED", lambda: P.fred.observations_csv(series_id, start)),
    ], f"FRED series {series_id}")
    info = None
    try:
        info = (await fetch(f"fred:info:{series_id}", TTL["macro"], [("FRED", lambda: P.fred.series_info(series_id))], "series info")).data
    except DataUnavailable as e:
        info_err = e.reason
    else:
        info_err = None
    pts = obs.data
    last = pts[-1]
    prev = pts[-2] if len(pts) > 1 else None
    yago = next((p for p in reversed(pts) if p["date"] <= (date.fromisoformat(last["date"]) - timedelta(days=360)).isoformat()), None)
    return {"id": series_id, "title": (info or {}).get("title") or ECO_TITLES.get(series_id), "info": info, "info_error": info_err,
            "observations": pts, "last": last, "prev": prev, "year_ago": yago,
            "chg": (last["value"] - prev["value"]) if prev else None,
            "yoy_pct": ((last["value"] / yago["value"] - 1) * 100) if yago and yago["value"] else None,
            "meta": obs.meta.to_dict()}


async def eco_search(text: str) -> dict:
    local = [{"id": sid, "title": t, "group": g} for g, items in ECO_SERIES for sid, t in items
             if text.lower() in sid.lower() or text.lower() in t.lower()]
    try:
        s = await fetch(f"fred:search:{text.lower()}", 86400, [("FRED", lambda: P.fred.search(text))], "FRED search")
        remote = [{"id": r["id"], "title": r.get("title"), "frequency": r.get("frequency_short"), "units": r.get("units_short"),
                   "last_updated": (r.get("last_updated") or "")[:10], "popularity": r.get("popularity")} for r in s.data]
        return {"local": local, "remote": remote, "meta": s.meta.to_dict()}
    except DataUnavailable as e:
        return {"local": local, "remote": None, "remote_error": e.reason}


def eco_catalog() -> dict:
    return {"groups": [{"group": g, "series": [{"id": s, "title": t} for s, t in items]} for g, items in ECO_SERIES]}


# ------------------------------------------------------------------ CAL
async def earnings_calendar(week: str = "this") -> dict:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    if week == "next":
        monday += timedelta(days=7)
    start, end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    s = await fetch(f"cal:{start}", TTL["calendar"], [("Finnhub", lambda: P.finnhub.earnings_calendar(start, end))], "earnings calendar", swr=3600)
    from .symbols import universe
    u = await universe()
    names = {r[0]: (r[1], r[2]) for r in u["rows"]}
    rows = []
    for r in s.data:
        sym = r.get("symbol")
        nm, ex = names.get(sym, (None, None))
        rows.append({"date": r.get("date"), "hour": {"bmo": "Before open", "amc": "After close", "dmh": "During market"}.get(r.get("hour") or "", r.get("hour") or None),
                     "symbol": sym, "name": nm, "exchange": ex, "listed": ex in ("Nasdaq", "NYSE", "CBOE"),
                     "eps_est": r.get("epsEstimate"), "eps_actual": r.get("epsActual"),
                     "rev_est": r.get("revenueEstimate"), "rev_actual": r.get("revenueActual"),
                     "quarter": r.get("quarter"), "year": r.get("year")})
    rows.sort(key=lambda r: (r["date"] or "", r["symbol"] or ""))
    return {"week": week, "start": start, "end": end, "rows": rows, "meta": s.meta.to_dict()}


async def warm() -> None:
    """Background cache warm-up for slow, slowly-changing sources (runs at startup)."""
    import logging
    from .macro import dashboard as macro_dashboard
    for name, coro in (("yield curve", curve), ("S&P 500 constituents", heatmap), ("macro dashboard", macro_dashboard)):
        try:
            await coro()
        except Exception as e:  # warm-up is best effort
            logging.getLogger("atlas").info("warm-up of %s skipped: %s", name, e)
