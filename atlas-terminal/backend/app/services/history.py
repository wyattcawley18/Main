"""Price history for CH. Daily spans come from one cached 5-year daily series (FMP primary, Yahoo
fallback) sliced locally, so switching 6M/YTD/1Y/5Y costs no extra API calls. Intraday and MAX come
from Yahoo (Finnhub candles are premium; FMP free history is capped at 5 years)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ..core.cache import TTL, fetch
from ..core.models import Sourced
from ..providers.registry import P

SPANS = ("1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "MAX")
DAILY = {"6M", "YTD", "1Y", "5Y"}


def _start_for(span: str) -> date:
    today = date.today()
    return {
        "6M": today - timedelta(days=183),
        "YTD": date(today.year, 1, 1),
        "1Y": today - timedelta(days=366),
        "5Y": today - timedelta(days=5 * 366),
    }[span]


async def get_history(symbol: str, span: str) -> Sourced:
    span = span.upper()
    if span not in SPANS:
        raise ValueError(f"span must be one of {', '.join(SPANS)}")
    if span in DAILY:
        attempts = []
        if not (symbol.startswith("^") or "=" in symbol or symbol.endswith("-USD")):
            attempts.append(("FMP", lambda: P.fmp.daily_history(symbol, years=5)))
        attempts.append(("Yahoo (yfinance)", lambda: P.yahoo.history(symbol, "5Y")))
        full = await fetch(f"hist:d5y:{symbol}", TTL["history_daily"], attempts, f"daily history {symbol}")
        cutoff = int(datetime.combine(_start_for(span), datetime.min.time(), tzinfo=timezone.utc).timestamp())
        bars = [b for b in full.data["bars"] if b["t"] >= cutoff]
        return Sourced({**full.data, "bars": bars, "span": span}, full.meta)
    ttl = TTL["history_intraday"] if span in ("1D", "5D", "1M") else TTL["history_daily"]
    res = await fetch(f"hist:{span}:{symbol}", ttl, [
        ("Yahoo (yfinance)", lambda: P.yahoo.history(symbol, span))], f"{span} history {symbol}", swr=600)
    return Sourced({**res.data, "span": span}, res.meta)
