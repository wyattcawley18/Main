"""CoinGecko markets. Demo key (header) gives 100/min & 10k/month; keyless ~5/min shared."""
from __future__ import annotations

from datetime import datetime

from ..config import settings
from ..core import http
from ..core.markets import classify
from ..core.models import Meta, MissingKey, NotFound, Sourced, iso, utcnow
from ..core.ratelimit import TokenBucket

NAME = "CoinGecko"
BASE = "https://api.coingecko.com/api/v3"


class CoinGecko:
    name = NAME

    def __init__(self, key: str | None = None):
        self.key = settings.coingecko_key if key is None else key
        # protect the 10k/month demo cap: ~25/min max, and results are cached 60s
        self.bucket = TokenBucket(NAME, rate=25 if self.key else 4, per=60, capacity=5 if self.key else 2)

    async def markets(self, limit: int = 100) -> Sourced:
        headers = {"x-cg-demo-api-key": self.key} if self.key else None
        r = await http.get(NAME, f"{BASE}/coins/markets", headers=headers, bucket=self.bucket, params={
            "vs_currency": "usd", "order": "market_cap_desc", "per_page": min(limit, 250), "page": 1,
            "price_change_percentage": "1h,24h,7d", "sparkline": "false"})
        j = r.json()
        if isinstance(j, dict) and (j.get("status") or {}).get("error_code"):
            code = j["status"]["error_code"]
            msg = j["status"].get("error_message", "")[:120]
            if code in (10002, 10010, 10011):
                http._key_rejected_until[NAME] = __import__("time").monotonic() + http.KEY_REJECT_COOLDOWN
                raise MissingKey(NAME, f"API key rejected ({code}) — check COINGECKO_API_KEY or leave it empty for keyless access")
            raise NotFound(NAME, msg)
        if not j:
            raise NotFound(NAME, "no coins returned")
        latest = max((c.get("last_updated") or "" for c in j), default=None)
        as_of = datetime.fromisoformat(latest.replace("Z", "+00:00")) if latest else None
        fr, dm = classify(as_of, always_open=True)
        return Sourced(j, Meta(source=NAME, fetched_at=iso(utcnow()), as_of=iso(as_of), freshness=fr, delay_min=dm,
                               note="Aggregated spot price across exchanges"))
