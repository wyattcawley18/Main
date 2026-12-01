"""Two-level cache (memory + SQLite) with single-flight, stale-on-error and negative caching,
plus the provider fallback engine used by every service."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable

from .models import DataUnavailable, Meta, ProviderError, Sourced

log = logging.getLogger("atlas.cache")

# Per data-type TTLs (seconds).
TTL = {
    "quote": 5,
    "tape": 15,
    "history_intraday": 60,
    "history_daily": 12 * 3600,
    "profile": 24 * 3600,
    "fundamentals": 24 * 3600,
    "metrics": 6 * 3600,
    "estimates": 12 * 3600,
    "news": 5 * 60,
    "filings": 6 * 3600,
    "xbrl": 24 * 3600,
    "ownership": 12 * 3600,
    "macro": 12 * 3600,
    "yield_curve": 3600,
    "fx": 3600,
    "crypto": 60,
    "options": 5 * 60,
    "calendar": 6 * 3600,
    "symbols": 7 * 86400,
    "movers": 5 * 60,
}
PERSIST_MIN_TTL = 600          # entries living >= 10 min are also written to SQLite
STALE_MAX_AGE = 7 * 86400      # how old a stale entry may be to serve after provider failure
NEGATIVE_TTL = 300             # "symbol not found everywhere" is remembered this long


class Cache:
    def __init__(self) -> None:
        self._mem: dict[str, tuple[float, float, dict]] = {}   # key -> (stored, expires, payload)
        self._neg: dict[str, tuple[float, DataUnavailable]] = {}
        self._inflight: dict[str, asyncio.Future] = {}

    def clear(self) -> None:
        self._mem.clear()
        self._neg.clear()

    async def _db_get(self, key: str) -> tuple[float, float, dict] | None:
        from .db import db
        if db is None:
            return None
        row = await db.fetchone("SELECT payload, stored, expires FROM cache WHERE key=?", (key,))
        if not row:
            return None
        return row["stored"], row["expires"], json.loads(row["payload"])

    async def age(self, key: str) -> float | None:
        entry = self._mem.get(key)
        return None if entry is None else time.time() - entry[0]

    async def get(self, key: str, allow_stale: bool = False) -> tuple[Sourced, bool] | None:
        """Return (value, is_fresh) or None."""
        now = time.time()
        entry = self._mem.get(key)
        if entry is None:
            entry = await self._db_get(key)
            if entry:
                self._mem[key] = entry
        if not entry:
            return None
        stored, expires, payload = entry
        fresh = now < expires
        if not fresh and not (allow_stale and now - stored < STALE_MAX_AGE):
            return None
        return Sourced(payload["data"], Meta(**payload["meta"])), fresh

    async def set(self, key: str, value: Sourced, ttl: float) -> None:
        now = time.time()
        payload = {"data": value.data, "meta": value.meta.to_dict()}
        self._mem[key] = (now, now + ttl, payload)
        if ttl >= PERSIST_MIN_TTL:
            from .db import db
            if db is not None:
                try:
                    await db.execute(
                        "INSERT INTO cache(key,payload,stored,expires) VALUES(?,?,?,?) "
                        "ON CONFLICT(key) DO UPDATE SET payload=excluded.payload, stored=excluded.stored, expires=excluded.expires",
                        (key, json.dumps(payload, default=str), now, now + ttl))
                except Exception as e:  # cache persistence must never break a request
                    log.warning("cache persist failed for %s: %s", key, e)

    def negative(self, key: str) -> DataUnavailable | None:
        hit = self._neg.get(key)
        if hit and time.time() < hit[0]:
            return hit[1]
        return None

    def set_negative(self, key: str, err: DataUnavailable) -> None:
        self._neg[key] = (time.time() + NEGATIVE_TTL, err)


cache = Cache()

Attempt = tuple[str, Callable[[], Awaitable[Sourced]]]


async def fetch(key: str, ttl: float, attempts: list[Attempt], what: str, force: bool = False,
                swr: float = 0) -> Sourced:
    """Serve `key` from cache, else try each provider in order (automatic fallback).

    `swr` (stale-while-revalidate): an expired entry younger than ttl+swr is returned immediately
    with its original timestamps while a background refresh runs — keeps responses instant
    without hiding the data's real age.

    If every provider fails with a transient error and an older cached copy exists, that copy is
    served marked `stale` with the failure reason — real data, honestly labelled, never invented.
    """
    if not force:
        hit = await cache.get(key, allow_stale=swr > 0)
        if hit and hit[1]:
            v = hit[0]
            return Sourced(v.data, v.meta.with_(cached=True))
        if hit and swr > 0:
            age = await cache.age(key)
            if age is not None and age < ttl + swr:
                if key not in cache._inflight:
                    task = asyncio.create_task(fetch(key, ttl, attempts, what, force=True))
                    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
                v = hit[0]
                return Sourced(v.data, v.meta.with_(cached=True))
        neg = cache.negative(key)
        if neg:
            raise neg

    if key in cache._inflight:
        return await asyncio.shield(cache._inflight[key])

    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    cache._inflight[key] = fut
    try:
        result = await _run_chain(key, ttl, attempts, what)
        fut.set_result(result)
        return result
    except BaseException as e:
        fut.set_exception(e)
        fut.exception()  # mark retrieved
        raise
    finally:
        cache._inflight.pop(key, None)


async def _run_chain(key: str, ttl: float, attempts: list[Attempt], what: str) -> Sourced:
    from . import health
    failures: list[dict] = []
    for name, call in attempts:
        try:
            value = await call()
        except ProviderError as e:
            failures.append(e.as_attempt())
            health.record_error(e.provider, e)
            continue
        except DataUnavailable as e:  # nested lookup (e.g. ticker -> CIK) failed: keep its reasons
            failures.extend(e.attempts)
            continue
        except Exception as e:  # unexpected parse/network error: treat as provider down
            log.exception("provider %s failed for %s", name, key)
            failures.append({"provider": name, "kind": "unavailable", "reason": f"{type(e).__name__}: {e}"[:200]})
            health.record_error(name, e)
            continue
        health.record_ok(value.meta.source)
        await cache.set(key, value, ttl)
        return value

    err = DataUnavailable(what, failures)
    kinds = {f["kind"] for f in failures}
    if kinds & {"rate_limited", "unavailable"}:
        stale = await cache.get(key, allow_stale=True)
        if stale:
            v = stale[0]
            return Sourced(v.data, v.meta.with_(cached=True, stale=True, note=f"Live refresh failed — {err.reason}"))
    if failures and kinds <= {"not_found", "unsupported", "missing_key"} and "not_found" in kinds:
        cache.set_negative(key, err)
    raise err
