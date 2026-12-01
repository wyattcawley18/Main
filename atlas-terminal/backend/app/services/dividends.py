"""DIV: dividend history (Yahoo full history; FMP free returns only 5 records), annual totals,
growth rates computed from complete calendar years, payout ratio and yield (Finnhub)."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import date

from ..core.cache import TTL, fetch
from ..core.markets import eod_meta
from ..core.models import DataUnavailable, Sourced
from ..providers.registry import P


async def _fmp_divs(symbol: str) -> Sourced:
    s = await P.fmp.dividends(symbol)
    rows = [{"date": r["date"], "amount": r.get("adjDividend") or r.get("dividend")} for r in s.data if r.get("date")]
    rows.sort(key=lambda r: r["date"])
    return Sourced(rows, eod_meta("FMP", as_of=rows[-1]["date"] if rows else None, note="FMP free plan: last 5 dividends"))


def cagr(a: float, b: float, years: int) -> float | None:
    if not a or a <= 0 or b is None or b <= 0 or years <= 0:
        return None
    return ((b / a) ** (1 / years) - 1) * 100


async def dividends(symbol: str) -> dict:
    hist_t = fetch(f"div:{symbol}", TTL["fundamentals"], [
        ("Yahoo (yfinance)", lambda: P.yahoo.dividends(symbol)),
        ("FMP", lambda: _fmp_divs(symbol)),
    ], f"dividends {symbol}")
    met_t = fetch(f"fh:metric:{symbol}", TTL["metrics"], [("Finnhub", lambda: P.finnhub.metrics(symbol))], f"metrics {symbol}")
    res = await asyncio.gather(hist_t, met_t, return_exceptions=True)
    hist, met = res
    if isinstance(hist, DataUnavailable):
        if isinstance(met, Sourced):
            return {"symbol": symbol, "history": None, "history_error": hist.reason, "metrics": _metrics(met),
                    "annual": [], "growth": {}}
        raise hist
    rows = hist.data
    by_year: dict[int, list[float]] = defaultdict(list)
    for r in rows:
        by_year[int(r["date"][:4])].append(r["amount"])
    this_year = date.today().year
    annual = [{"year": y, "total": sum(v), "count": len(v), "complete": y < this_year} for y, v in sorted(by_year.items(), reverse=True)]
    complete = [a for a in annual if a["complete"]]
    growth = {}
    if complete:
        last = complete[0]
        for n in (1, 3, 5, 10):
            base = next((a for a in complete if a["year"] == last["year"] - n), None)
            growth[f"{n}y"] = cagr(base["total"], last["total"], n) if base else None
    freq = complete[0]["count"] if complete else None
    return {
        "symbol": symbol,
        "history": {"rows": sorted(rows, key=lambda r: r["date"], reverse=True), "meta": hist.meta.to_dict()},
        "annual": annual,
        "growth": growth,
        "growth_note": "CAGR of calendar-year dividend totals, complete years only (computed locally)",
        "frequency": freq,
        "metrics": _metrics(met) if isinstance(met, Sourced) else {"error": getattr(met, "reason", str(met))},
    }


def _metrics(met: Sourced) -> dict:
    m = met.data
    return {"meta": met.meta.to_dict(), "payout_ratio": m.get("payoutRatioTTM"), "yield_ttm": m.get("currentDividendYieldTTM"),
            "yield_indicated": m.get("dividendYieldIndicatedAnnual"), "dps_ttm": m.get("dividendPerShareTTM"),
            "dps_indicated": m.get("dividendIndicatedAnnual"), "growth_5y_finnhub": m.get("dividendGrowthRate5Y")}
