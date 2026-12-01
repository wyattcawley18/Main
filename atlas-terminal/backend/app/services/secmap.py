"""Ticker -> CIK via the cached SEC ticker list."""
from __future__ import annotations

from ..core.cache import TTL, fetch
from ..core.models import DataUnavailable, NotFound
from ..providers.registry import P


async def cik_for(symbol: str) -> int:
    lst = await fetch("sec:tickers", TTL["symbols"], [("SEC EDGAR", P.sec.company_tickers)], "ticker list")
    s = symbol.upper().replace(".", "-")
    for r in lst.data:
        t = (r.get("ticker") or "").upper()
        if t == s or t == symbol.upper():
            return int(r["cik"])
    raise DataUnavailable(f"SEC CIK for {symbol}", [NotFound("SEC EDGAR", f"{symbol} is not an SEC-registered ticker").as_attempt()])
