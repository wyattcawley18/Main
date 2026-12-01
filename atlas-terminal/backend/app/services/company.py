"""DES: company overview assembled field-by-field from FMP and Finnhub, each value attributed."""
from __future__ import annotations

import asyncio

from ..core.cache import TTL, fetch
from ..core.models import DataUnavailable, Sourced, field_value
from ..providers.registry import P


async def _safe(coro):
    try:
        return await coro
    except DataUnavailable as e:
        return e


def _mul(x, k):
    return None if x is None else x * k


async def des(symbol: str) -> dict:
    tasks = {
        "fmp_profile": fetch(f"fmp:profile:{symbol}", TTL["profile"], [("FMP", lambda: P.fmp.profile(symbol))], "profile"),
        "fmp_km": fetch(f"fmp:kmttm:{symbol}", TTL["fundamentals"], [("FMP", lambda: P.fmp.key_metrics_ttm(symbol))], "key metrics"),
        "fmp_float": fetch(f"fmp:float:{symbol}", TTL["fundamentals"], [("FMP", lambda: P.fmp.shares_float(symbol))], "share float"),
        "fh_profile": fetch(f"fh:profile2:{symbol}", TTL["profile"], [("Finnhub", lambda: P.finnhub.profile2(symbol))], "profile"),
        "fh_metric": fetch(f"fh:metric:{symbol}", TTL["metrics"], [("Finnhub", lambda: P.finnhub.metrics(symbol))], "metrics"),
        "yh_info": fetch(f"yh:info:{symbol}", TTL["metrics"], [("Yahoo (yfinance)", lambda: P.yahoo.info(symbol))], "quote summary"),
        "fh_earn": fetch(f"fh:nextearn:{symbol}", TTL["calendar"], [("Finnhub", lambda: P.finnhub.next_earnings(symbol))], "earnings date"),
    }
    keys = list(tasks)
    results = dict(zip(keys, await asyncio.gather(*(_safe(t) for t in tasks.values()))))
    ok = {k: v for k, v in results.items() if isinstance(v, Sourced)}
    if not any(k in ok for k in ("fmp_profile", "fh_profile", "fh_metric", "yh_info")):
        attempts = [a for v in results.values() if isinstance(v, DataUnavailable) for a in v.attempts]
        raise DataUnavailable(f"company overview {symbol}", attempts)

    def get(src: str, key: str, scale: float | None = None):
        s = ok.get(src)
        if not s or not isinstance(s.data, dict):
            return None, None
        v = s.data.get(key)
        if v is None or v == "":
            return None, s.meta
        return (_mul(v, scale) if scale else v), s.meta

    def reason_for(*srcs):
        parts = []
        for s in srcs:
            r = results.get(s)
            if isinstance(r, DataUnavailable):
                parts.append(r.reason)
            elif isinstance(r, Sourced):
                parts.append(f"{r.meta.source}: not reported for this symbol")
        return "; ".join(dict.fromkeys(parts)) or "not available"

    def pick(*cands, note: str | None = None):
        """cands: (src, key[, scale]) tried in order; first non-empty wins."""
        for c in cands:
            v, m = get(*c)
            if v is not None:
                f = field_value(v, m)
                if note:
                    f["note"] = note
                return f
        return field_value(None, None, reason_for(*[c[0] for c in cands]))

    prof = ok.get("fmp_profile").data if "fmp_profile" in ok else {}
    hq_parts = [prof.get("address"), prof.get("city"), prof.get("state"), prof.get("country")]
    hq = ", ".join(p for p in hq_parts if p) or None
    fmeta = ok["fmp_profile"].meta if "fmp_profile" in ok else None

    hi52 = pick(("fh_metric", "52WeekHigh"), ("yh_info", "fiftyTwoWeekHigh"))
    lo52 = pick(("fh_metric", "52WeekLow"), ("yh_info", "fiftyTwoWeekLow"))
    if hi52["v"] is None and prof.get("range"):
        try:
            lo, hi = [float(x) for x in str(prof["range"]).split("-")]
            hi52, lo52 = field_value(hi, fmeta), field_value(lo, fmeta)
        except ValueError:
            pass

    earn = ok.get("fh_earn")
    if earn and earn.data:
        e = earn.data
        next_earn = {**field_value(e.get("date"), earn.meta),
                     "note": f"{e.get('hour') or ''} EPS est {e.get('epsEstimate')}".strip() if e.get("epsEstimate") is not None else e.get("hour")}
    elif "yh_info" in ok and ok["yh_info"].data.get("nextEarnings"):
        y = ok["yh_info"]
        next_earn = {**field_value(y.data["nextEarnings"], y.meta),
                     "note": "estimated" if y.data.get("isEarningsDateEstimate") else None}
    elif earn:
        next_earn = field_value(None, earn.meta, "no earnings date announced in the next 150 days")
    else:
        next_earn = field_value(None, None, reason_for("fh_earn", "yh_info"))

    yh = ("yh_info",)
    fields = {
        "name": pick(("fmp_profile", "companyName"), ("fh_profile", "name"), (*yh, "longName")),
        "description": pick(("fmp_profile", "description"), (*yh, "longBusinessSummary")),
        "sector": pick(("fmp_profile", "sector"), (*yh, "sector")),
        "industry": pick(("fmp_profile", "industry"), ("fh_profile", "finnhubIndustry"), (*yh, "industry")),
        "employees": pick(("fmp_profile", "fullTimeEmployees"), (*yh, "fullTimeEmployees")),
        "hq": field_value(hq, fmeta) if hq else pick((*yh, "hq")),
        "country": pick(("fmp_profile", "country"), ("fh_profile", "country"), (*yh, "country")),
        "website": pick(("fmp_profile", "website"), ("fh_profile", "weburl"), (*yh, "website")),
        "ceo": pick(("fmp_profile", "ceo")),
        "exchange": pick(("fmp_profile", "exchangeFullName"), ("fh_profile", "exchange"), (*yh, "fullExchangeName")),
        "ipo_date": pick(("fmp_profile", "ipoDate"), ("fh_profile", "ipo")),
        "currency": pick(("fmp_profile", "currency"), ("fh_profile", "currency"), (*yh, "currency")),
        "category": pick((*yh, "category")),
        "total_assets": pick((*yh, "totalAssets")),
        "market_cap": pick(("fmp_profile", "marketCap"), ("fh_metric", "marketCapitalization", 1e6), ("fh_profile", "marketCapitalization", 1e6), (*yh, "marketCap")),
        "enterprise_value": pick(("fmp_km", "enterpriseValueTTM"), ("fh_metric", "enterpriseValue", 1e6), (*yh, "enterpriseValue")),
        "pe": pick(("fh_metric", "peTTM"), ("fh_metric", "peBasicExclExtraTTM"), (*yh, "trailingPE"), note="trailing twelve months"),
        "pb": pick(("fh_metric", "pbQuarterly"), ("fh_metric", "pbAnnual"), (*yh, "priceToBook")),
        "ev_ebitda": pick(("fmp_km", "evToEBITDATTM"), ("fh_metric", "evEbitdaTTM"), (*yh, "enterpriseToEbitda")),
        "div_yield": pick(("fh_metric", "currentDividendYieldTTM"), ("fh_metric", "dividendYieldIndicatedAnnual"), (*yh, "dividendYieldPct"), note="percent"),
        "beta": pick(("fh_metric", "beta"), ("fmp_profile", "beta"), (*yh, "beta"), (*yh, "beta3Year")),
        "high_52w": hi52,
        "low_52w": lo52,
        "shares_out": pick(("fmp_float", "outstandingShares"), ("fh_profile", "shareOutstanding", 1e6), (*yh, "sharesOutstanding")),
        "float": pick(("fmp_float", "floatShares"), (*yh, "floatShares")),
        "next_earnings": next_earn,
        "is_etf": pick(("fmp_profile", "isEtf")),
    }
    return {
        "symbol": symbol,
        "fields": fields,
        "sources": {k: (v.meta.to_dict() if isinstance(v, Sourced) else {"error": v.reason}) for k, v in results.items()},
    }
