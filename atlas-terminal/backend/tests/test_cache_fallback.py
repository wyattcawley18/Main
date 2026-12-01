import asyncio

import pytest

from app.core.cache import cache, fetch
from app.core.models import DataUnavailable, Meta, NotFound, ProviderDown, RateLimited, Sourced


def ok(source="A", value=1):
    async def f():
        return Sourced({"v": value}, Meta(source=source, fetched_at="2026-01-01T00:00:00Z"))
    return f


def fail(exc):
    async def f():
        raise exc
    return f


async def test_first_provider_wins_and_is_cached():
    calls = []

    async def a():
        calls.append("a")
        return await ok("A")()

    r1 = await fetch("k1", 60, [("A", a), ("B", ok("B"))], "thing")
    r2 = await fetch("k1", 60, [("A", a), ("B", ok("B"))], "thing")
    assert r1.meta.source == "A" and not r1.meta.cached
    assert r2.meta.cached and calls == ["a"]


async def test_fallback_when_rate_limited():
    r = await fetch("k2", 60, [("A", fail(RateLimited("A", "local rate limit"))), ("B", ok("B"))], "thing")
    assert r.meta.source == "B"


async def test_all_fail_reports_every_reason():
    with pytest.raises(DataUnavailable) as e:
        await fetch("k3", 60, [("A", fail(NotFound("A", "no quote"))), ("B", fail(NotFound("B", "404")))], "quote FAKE")
    assert e.value.status == 404
    assert [a["provider"] for a in e.value.attempts] == ["A", "B"]
    assert "A: no quote" in e.value.reason


async def test_not_found_is_negatively_cached():
    n = {"c": 0}

    async def a():
        n["c"] += 1
        raise NotFound("A", "nope")

    for _ in range(3):
        with pytest.raises(DataUnavailable):
            await fetch("k4", 60, [("A", a)], "x")
    assert n["c"] == 1


async def test_stale_served_when_providers_down():
    await fetch("k5", 0.01, [("A", ok("A", 42))], "x")
    await asyncio.sleep(0.02)
    r = await fetch("k5", 60, [("A", fail(ProviderDown("A", "timeout")))], "x")
    assert r.data == {"v": 42}
    assert r.meta.stale and "timeout" in r.meta.note


async def test_no_stale_no_data_is_unavailable_503():
    with pytest.raises(DataUnavailable) as e:
        await fetch("k6", 60, [("A", fail(ProviderDown("A", "timeout")))], "x")
    assert e.value.status == 503


async def test_single_flight_dedupes_concurrent_calls():
    n = {"c": 0}

    async def slow():
        n["c"] += 1
        await asyncio.sleep(0.05)
        return await ok("A")()

    res = await asyncio.gather(*(fetch("k7", 60, [("A", slow)], "x") for _ in range(5)))
    assert n["c"] == 1 and all(r.data == {"v": 1} for r in res)


async def test_persistent_cache_survives_memory_clear():
    await fetch("k8", 3600, [("A", ok("A", 7))], "x")
    cache._mem.clear()
    hit = await cache.get("k8")
    assert hit and hit[0].data == {"v": 7} and hit[1]


async def test_stale_while_revalidate_returns_instantly_and_refreshes():
    n = {"c": 0}

    async def a():
        n["c"] += 1
        return await ok("A", n["c"])()

    await fetch("k9", 0.01, [("A", a)], "x", swr=60)
    await asyncio.sleep(0.02)
    r = await fetch("k9", 0.01, [("A", a)], "x", swr=60)
    assert r.data == {"v": 1} and r.meta.cached      # old value served immediately
    await asyncio.sleep(0.02)
    assert n["c"] == 2                                # background refresh happened
