"""Finnhub: quotes, WebSocket trades, company profile & basic metrics, news, earnings calendar, insiders."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ..config import settings
from ..core import http
from ..core.markets import eod_meta, market_meta
from ..core.models import Meta, MissingKey, NotFound, Sourced, Unsupported, iso, utcnow
from ..core.ratelimit import TokenBucket

BASE = "https://finnhub.io/api/v1"
NAME = "Finnhub"


def _num(x):
    return None if x is None or x == "" else x


class Finnhub:
    name = NAME

    def __init__(self, key: str | None = None):
        self.key = settings.finnhub_key if key is None else key
        # Free tier: 60/min. Keep 5 in reserve.
        self.bucket = TokenBucket(NAME, rate=55, per=60, capacity=10)

    @property
    def configured(self) -> bool:
        return bool(self.key)

    async def _get(self, path: str, _wait: float = 2.0, **params):
        if not self.key:
            raise MissingKey(NAME, "FINNHUB_API_KEY not set in .env")
        r = await http.get(NAME, f"{BASE}{path}", params=params or None,
                           headers={"X-Finnhub-Token": self.key}, bucket=self.bucket, bucket_wait=_wait)
        return r.json()

    # ------------------------------------------------------------------ quotes
    async def quote(self, symbol: str, max_wait: float = 2.0) -> Sourced:
        if symbol.startswith("^") or "=" in symbol or symbol.endswith("-USD"):
            raise Unsupported(NAME, "indices/futures/FX/crypto quotes not on the free plan")
        j = await self._get("/quote", _wait=max_wait, symbol=symbol)
        if not j or not j.get("t") or (j.get("c") in (0, None) and j.get("pc") in (0, None)):
            raise NotFound(NAME, f"no quote for {symbol}")
        ts = datetime.fromtimestamp(j["t"], tz=timezone.utc)
        data = {
            "symbol": symbol,
            "last": _num(j.get("c")),
            "change": _num(j.get("d")),
            "change_pct": _num(j.get("dp")),
            "open": _num(j.get("o")),
            "high": _num(j.get("h")),
            "low": _num(j.get("l")),
            "prev_close": _num(j.get("pc")),
        }
        return Sourced(data, market_meta(NAME, ts, symbol))

    # ------------------------------------------------------------------ profile / metrics
    async def profile2(self, symbol: str) -> Sourced:
        j = await self._get("/stock/profile2", symbol=symbol)
        if not j:
            raise NotFound(NAME, f"no profile for {symbol}")
        return Sourced(j, eod_meta(NAME))

    async def metrics(self, symbol: str) -> Sourced:
        j = await self._get("/stock/metric", symbol=symbol, metric="all")
        m = (j or {}).get("metric") or {}
        if not m:
            raise NotFound(NAME, f"no metrics for {symbol}")
        return Sourced(m, eod_meta(NAME, note="Finnhub basic financials (TTM/annual)"))

    async def next_earnings(self, symbol: str) -> Sourced:
        today = date.today()
        j = await self._get("/calendar/earnings", symbol=symbol,
                            **{"from": today.isoformat(), "to": (today + timedelta(days=150)).isoformat()})
        rows = sorted((j or {}).get("earningsCalendar") or [], key=lambda r: r.get("date") or "")
        rows = [r for r in rows if (r.get("date") or "") >= today.isoformat()]
        return Sourced(rows[0] if rows else None, eod_meta(NAME))

    async def search(self, q: str) -> Sourced:
        j = await self._get("/search", q=q)
        return Sourced(j.get("result") or [], Meta(source=NAME, fetched_at=iso(utcnow())))

    # ------------------------------------------------------------------ estimates / news / insiders / peers
    async def recommendation(self, symbol: str) -> Sourced:
        j = await self._get("/stock/recommendation", symbol=symbol)
        if not j:
            raise NotFound(NAME, f"no analyst recommendations for {symbol}")
        return Sourced(j, eod_meta(NAME, as_of=j[0].get("period")))

    async def earnings_surprises(self, symbol: str) -> Sourced:
        j = await self._get("/stock/earnings", symbol=symbol)
        if not j:
            raise NotFound(NAME, f"no earnings history for {symbol}")
        return Sourced(j, eod_meta(NAME, as_of=j[0].get("period"), note="Free plan: last 4 quarters"))

    async def company_news(self, symbol: str, days: int = 14) -> Sourced:
        today = date.today()
        j = await self._get("/company-news", symbol=symbol,
                            **{"from": (today - timedelta(days=days)).isoformat(), "to": today.isoformat()})
        return Sourced(j or [], Meta(source=NAME, fetched_at=iso(utcnow()), freshness="DELAYED", note="news feed"))

    async def market_news(self, category: str = "general") -> Sourced:
        j = await self._get("/news", category=category)
        return Sourced(j or [], Meta(source=NAME, fetched_at=iso(utcnow()), freshness="DELAYED", note="news feed"))

    async def insider_transactions(self, symbol: str) -> Sourced:
        j = await self._get("/stock/insider-transactions", symbol=symbol)
        rows = (j or {}).get("data") or []
        return Sourced(rows, eod_meta(NAME, as_of=rows[0].get("filingDate") if rows else None, note="SEC Form 3/4/5 via Finnhub"))

    async def peers(self, symbol: str) -> Sourced:
        j = await self._get("/stock/peers", symbol=symbol)
        peers = [p for p in (j or []) if p and p != symbol]
        if not peers:
            raise NotFound(NAME, f"no peers for {symbol}")
        return Sourced(peers, eod_meta(NAME))

    async def earnings_calendar(self, start: str, end: str) -> Sourced:
        j = await self._get("/calendar/earnings", **{"from": start, "to": end})
        return Sourced((j or {}).get("earningsCalendar") or [], eod_meta(NAME))

    async def earnings_calendar_symbol(self, symbol: str, start: str, end: str) -> Sourced:
        """One symbol's report dates in a window, with bmo/amc timing and EPS/revenue (free plan: about the last and next report)."""
        j = await self._get("/calendar/earnings", symbol=symbol, **{"from": start, "to": end})
        rows = sorted((j or {}).get("earningsCalendar") or [], key=lambda r: r.get("date") or "", reverse=True)
        if not rows:
            raise NotFound(NAME, f"no earnings calendar entries for {symbol}")
        return Sourced(rows, eod_meta(NAME, note="Finnhub earnings calendar"))
