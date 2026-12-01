"""Per-provider rate limiting: a token bucket for per-second/minute limits plus a persistent daily quota."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from .models import RateLimited


class TokenBucket:
    """`rate` requests per `per` seconds, refilled continuously. Bursts up to `capacity`."""

    def __init__(self, provider: str, rate: float, per: float = 60.0, capacity: float | None = None,
                 clock=time.monotonic):
        self.provider = provider
        self.rate = rate
        self.per = per
        self.capacity = capacity if capacity is not None else max(1.0, rate)
        self.tokens = self.capacity
        self._clock = clock
        self.updated = clock()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = self._clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate / self.per)
        self.updated = now

    def wait_time(self) -> float:
        self._refill()
        if self.tokens >= 1:
            return 0.0
        return (1 - self.tokens) * self.per / self.rate

    async def acquire(self, max_wait: float = 2.0) -> None:
        """Take a token, sleeping up to `max_wait`. Raise RateLimited instead of queueing forever,
        so the caller can fall back to another provider immediately."""
        async with self._lock:
            wait = self.wait_time()
            if wait > max_wait:
                raise RateLimited(self.provider, f"local rate limit ({self.rate:g}/{self.per:g}s) — retry in {wait:.1f}s")
            if wait > 0:
                await asyncio.sleep(wait)
                self._refill()
            self.tokens -= 1

    def penalize(self, seconds: float) -> None:
        """Provider told us 429: drain the bucket so we back off for `seconds`."""
        self._refill()
        self.tokens = min(self.tokens, -seconds * self.rate / self.per)


class DailyQuota:
    """Counts calls per UTC day in SQLite so restarts don't reset the budget."""

    def __init__(self, provider: str, limit: int):
        self.provider = provider
        self.limit = limit
        self._mem: dict[str, int] = {}

    @staticmethod
    def today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    async def used(self) -> int:
        from .db import db
        day = self.today()
        if db is None:
            return self._mem.get(day, 0)
        row = await db.fetchone("SELECT count FROM quota WHERE provider=? AND day=?", (self.provider, day))
        return int(row["count"]) if row else 0

    async def consume(self) -> None:
        from .db import db
        day = self.today()
        used = await self.used()
        if used >= self.limit:
            raise RateLimited(self.provider, f"daily quota reached ({used}/{self.limit} calls today, resets 00:00 UTC)")
        if db is None:
            self._mem[day] = used + 1
            return
        await db.execute(
            "INSERT INTO quota(provider, day, count) VALUES(?,?,1) "
            "ON CONFLICT(provider, day) DO UPDATE SET count=count+1", (self.provider, day))

    async def exhaust(self) -> None:
        """Provider says our real quota is gone (429). Mark the day as used up."""
        from .db import db
        day = self.today()
        if db is None:
            self._mem[day] = self.limit
            return
        await db.execute(
            "INSERT INTO quota(provider, day, count) VALUES(?,?,?) "
            "ON CONFLICT(provider, day) DO UPDATE SET count=excluded.count", (self.provider, day, self.limit))
