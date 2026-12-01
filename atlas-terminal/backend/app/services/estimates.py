"""EST: analyst estimates, price targets, recommendation breakdown, earnings surprises."""
from __future__ import annotations

import asyncio

from ..core.cache import TTL, fetch
from ..core.models import DataUnavailable, Sourced
from ..providers.registry import P
from .quotes import get_quote


async def _safe(c):
    try:
        return await c
    except DataUnavailable as e:
        return e


def _part(x):
    return x.to_dict() if isinstance(x, Sourced) else {"error": {"reason": x.reason, "attempts": x.attempts}}


async def estimates(symbol: str) -> dict:
    T = TTL["estimates"]
    recs, rec_fmp, targets, est, surprises, earn_fmp, quote = await asyncio.gather(
        _safe(fetch(f"fh:rec:{symbol}", T, [("Finnhub", lambda: P.finnhub.recommendation(symbol))], "recommendations")),
        _safe(fetch(f"fmp:grades:{symbol}", T, [("FMP", lambda: P.fmp.grades_consensus(symbol))], "ratings consensus")),
        _safe(fetch(f"fmp:pt:{symbol}", T, [("FMP", lambda: P.fmp.price_target_consensus(symbol))], "price targets")),
        _safe(fetch(f"fmp:est:{symbol}", T, [("FMP", lambda: P.fmp.analyst_estimates(symbol))], "analyst estimates")),
        _safe(fetch(f"fh:earn:{symbol}", T, [("Finnhub", lambda: P.finnhub.earnings_surprises(symbol))], "earnings surprises")),
        _safe(fetch(f"fmp:earn:{symbol}", T, [("FMP", lambda: P.fmp.earnings(symbol))], "earnings history")),
        _safe(get_quote(symbol)),
    )
    parts = [recs, rec_fmp, targets, est, surprises, earn_fmp]
    if all(isinstance(p, DataUnavailable) for p in parts):
        raise DataUnavailable(f"estimates {symbol}", [a for p in parts for a in p.attempts])

    # earnings history: Finnhub (with surprise %) + FMP (adds the next scheduled report & revenue)
    history = []
    if isinstance(surprises, Sourced):
        for r in surprises.data:
            history.append({"date": r.get("period"), "eps_est": r.get("estimate"), "eps_actual": r.get("actual"),
                            "surprise": r.get("surprise"), "surprise_pct": r.get("surprisePercent"),
                            "rev_est": None, "rev_actual": None, "source": "Finnhub"})
    if isinstance(earn_fmp, Sourced):
        seen = {h["date"][:7] for h in history if h.get("date")}
        for r in earn_fmp.data:
            ea, ee = r.get("epsActual"), r.get("epsEstimated")
            row = {"date": r.get("date"), "eps_est": ee, "eps_actual": ea,
                   "surprise": (ea - ee) if ea is not None and ee is not None else None,
                   "surprise_pct": ((ea - ee) / abs(ee) * 100) if ea is not None and ee not in (None, 0) else None,
                   "rev_est": r.get("revenueEstimated"), "rev_actual": r.get("revenueActual"), "source": "FMP"}
            # Finnhub reports by fiscal period end, FMP by report date: keep both unless same month
            if (r.get("date") or "")[:7] not in seen:
                history.append(row)
    history.sort(key=lambda h: h.get("date") or "", reverse=True)

    last = quote.data.get("last") if isinstance(quote, Sourced) else None
    tgt = None
    if isinstance(targets, Sourced):
        t = targets.data
        cons = t.get("targetConsensus")
        tgt = {**t, "last": last, "upside_pct": ((cons / last - 1) * 100) if cons and last else None}

    return {
        "symbol": symbol,
        "recommendations": _part(recs),
        "ratings_consensus": _part(rec_fmp),
        "price_target": {"data": tgt, "meta": targets.meta.to_dict()} if tgt else _part(targets),
        "quote_meta": quote.meta.to_dict() if isinstance(quote, Sourced) else None,
        "estimates": _part(est),
        "earnings": {"rows": history,
                     "meta": [x.meta.to_dict() for x in (surprises, earn_fmp) if isinstance(x, Sourced)],
                     "errors": [x.reason for x in (surprises, earn_fmp) if isinstance(x, DataUnavailable)]},
    }
