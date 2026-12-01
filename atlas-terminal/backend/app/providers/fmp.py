"""Financial Modeling Prep (stable API): profiles, statements, ratios, estimates, peers, screener, EOD history.

Free plan = 250 calls/day, so every call goes through a persistent daily quota and results are cached long.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ..config import settings
from ..core import http
from ..core.markets import eod_meta
from ..core.models import MissingKey, NotFound, Sourced
from ..core.ratelimit import DailyQuota, TokenBucket

BASE = "https://financialmodelingprep.com/stable"
NAME = "FMP"
# Development sentinel: when the key is injected by an outbound proxy, send it only as a header.
_PROXY_SENTINEL = "proxy-injected"


class FMP:
    name = NAME

    def __init__(self, key: str | None = None, daily_limit: int | None = None):
        self.key = settings.fmp_key if key is None else key
        self.bucket = TokenBucket(NAME, rate=240, per=60, capacity=10)
        self.quota = DailyQuota(NAME, daily_limit or settings.fmp_daily_limit)

    @property
    def configured(self) -> bool:
        return bool(self.key)

    async def _get(self, path: str, **params):
        if not self.key:
            raise MissingKey(NAME, "FMP_API_KEY not set in .env")
        if self.key != _PROXY_SENTINEL:
            params["apikey"] = self.key
        r = await http.get(NAME, f"{BASE}{path}", params=params, headers={"apikey": self.key},
                           bucket=self.bucket, quota=self.quota)
        j = r.json()
        if isinstance(j, dict) and j.get("Error Message"):
            msg = j["Error Message"]
            if "Invalid API KEY" in msg:
                http._key_rejected_until[NAME] = __import__("time").monotonic() + http.KEY_REJECT_COOLDOWN
                raise MissingKey(NAME, "API key rejected — check FMP_API_KEY")
            if "Limit Reach" in msg:
                await self.quota.exhaust()
                from ..core.models import RateLimited
                raise RateLimited(NAME, "FMP daily limit reached")
            from ..core.models import Unsupported
            raise Unsupported(NAME, msg[:160])
        return j

    async def _first(self, path: str, symbol: str, what: str, **params) -> dict:
        j = await self._get(path, symbol=symbol, **params)
        if not j:
            raise NotFound(NAME, f"no {what} for {symbol}")
        return j[0] if isinstance(j, list) else j

    async def profile(self, symbol: str) -> Sourced:
        return Sourced(await self._first("/profile", symbol, "profile"), eod_meta(NAME))

    async def key_metrics_ttm(self, symbol: str) -> Sourced:
        return Sourced(await self._first("/key-metrics-ttm", symbol, "key metrics"), eod_meta(NAME, note="TTM"))

    async def ratios_ttm(self, symbol: str) -> Sourced:
        return Sourced(await self._first("/ratios-ttm", symbol, "ratios"), eod_meta(NAME, note="TTM"))

    async def shares_float(self, symbol: str) -> Sourced:
        j = await self._first("/shares-float", symbol, "share float")
        return Sourced(j, eod_meta(NAME, as_of=j.get("date")))

    async def daily_history(self, symbol: str, years: int = 5) -> Sourced:
        start = (date.today() - timedelta(days=365 * years + 7)).isoformat()
        j = await self._get("/historical-price-eod/full", symbol=symbol, **{"from": start})
        rows = j if isinstance(j, list) else (j or {}).get("historical") or []
        if not rows:
            raise NotFound(NAME, f"no price history for {symbol}")
        bars = []
        for r in sorted(rows, key=lambda r: r["date"]):
            t = int(datetime.fromisoformat(r["date"]).replace(tzinfo=timezone.utc).timestamp())
            bars.append({"t": t, "d": r["date"][:10], "o": r.get("open"), "h": r.get("high"), "l": r.get("low"),
                         "c": r.get("close"), "v": r.get("volume")})
        return Sourced({"interval": "1d", "bars": bars}, eod_meta(NAME, as_of=max(r["date"] for r in rows)))

    # ------------------------------------------------------------------ estimates / peers / dividends
    async def list_endpoint(self, path: str, symbol: str, what: str, **params) -> Sourced:
        j = await self._get(path, symbol=symbol, **params)
        if not j:
            raise NotFound(NAME, f"no {what} for {symbol}")
        return Sourced(j, eod_meta(NAME))

    async def analyst_estimates(self, symbol: str, period: str = "annual") -> Sourced:
        return await self.list_endpoint("/analyst-estimates", symbol, "analyst estimates", period=period, limit=10)

    async def price_target_consensus(self, symbol: str) -> Sourced:
        s = await self.list_endpoint("/price-target-consensus", symbol, "price targets")
        return Sourced(s.data[0], s.meta)

    async def grades_consensus(self, symbol: str) -> Sourced:
        s = await self.list_endpoint("/grades-consensus", symbol, "analyst ratings")
        return Sourced(s.data[0], s.meta)

    async def earnings(self, symbol: str) -> Sourced:
        return await self.list_endpoint("/earnings", symbol, "earnings history", limit=5)

    async def peers(self, symbol: str) -> Sourced:
        return await self.list_endpoint("/stock-peers", symbol, "peers")

    async def dividends(self, symbol: str) -> Sourced:
        return await self.list_endpoint("/dividends", symbol, "dividends", limit=5)

    async def movers(self, kind: str) -> Sourced:
        path = {"gainers": "/biggest-gainers", "losers": "/biggest-losers", "active": "/most-actives"}[kind]
        j = await self._get(path)
        if not j:
            raise NotFound(NAME, f"no {kind} returned")
        rows = [{"symbol": r.get("symbol"), "name": r.get("name"), "last": r.get("price"), "change": r.get("change"),
                 "change_pct": r.get("changesPercentage"), "exchange": r.get("exchange")} for r in j]
        from ..core.models import Meta, iso, utcnow
        return Sourced(rows, Meta(source=NAME, fetched_at=iso(utcnow()), freshness="DELAYED", note="FMP market movers (all US listings)"))
