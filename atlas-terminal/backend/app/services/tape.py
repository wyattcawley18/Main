"""Top-bar ticker tape: major indices, rates, commodities, FX, crypto in ONE batched Yahoo call
(index/futures quotes are not available on Finnhub's free tier)."""
from __future__ import annotations

from ..core.cache import cache
from ..core.models import Sourced
from .quotes import batch_quotes

TAPE = [
    ("^GSPC", "S&P 500"), ("^DJI", "DOW"), ("^IXIC", "NASDAQ"), ("^RUT", "RUSSELL 2K"), ("^VIX", "VIX"),
    ("^TNX", "US10Y"), ("^FTSE", "FTSE 100"), ("^GDAXI", "DAX"), ("^N225", "NIKKEI"), ("^HSI", "HANG SENG"),
    ("CL=F", "WTI"), ("GC=F", "GOLD"), ("EURUSD=X", "EUR/USD"), ("USDJPY=X", "USD/JPY"), ("BTC-USD", "BITCOIN"),
]


async def tape() -> list[dict]:
    quotes = await batch_quotes([s for s, _ in TAPE])
    out = []
    for sym, label in TAPE:
        q = quotes.get(sym) or {}
        out.append({"symbol": sym, "label": label, **q})
    return out
