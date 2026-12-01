import pytest

from app.core.models import RateLimited
from app.core.ratelimit import DailyQuota, TokenBucket


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


async def test_bucket_allows_burst_then_refuses_without_blocking():
    clk = Clock()
    b = TokenBucket("X", rate=60, per=60, capacity=3, clock=clk)
    for _ in range(3):
        await b.acquire(max_wait=0)
    with pytest.raises(RateLimited) as e:
        await b.acquire(max_wait=0)
    assert "local rate limit" in e.value.reason


async def test_bucket_refills_over_time():
    clk = Clock()
    b = TokenBucket("X", rate=60, per=60, capacity=1, clock=clk)
    await b.acquire(max_wait=0)
    clk.t += 1.0  # 60/min => one token per second
    await b.acquire(max_wait=0)


async def test_penalize_backs_off():
    clk = Clock()
    b = TokenBucket("X", rate=60, per=60, capacity=5, clock=clk)
    b.penalize(30)
    assert b.wait_time() > 29
    with pytest.raises(RateLimited):
        await b.acquire(max_wait=1)


async def test_daily_quota_persists_and_exhausts():
    q = DailyQuota("FMPX", limit=2)
    await q.consume()
    await q.consume()
    assert await q.used() == 2
    with pytest.raises(RateLimited) as e:
        await q.consume()
    assert "daily quota" in e.value.reason
    # a fresh object (e.g. after restart) sees the same count from SQLite
    assert await DailyQuota("FMPX", limit=2).used() == 2


async def test_quota_exhaust_marks_day_used():
    q = DailyQuota("FMPY", limit=10)
    await q.exhaust()
    with pytest.raises(RateLimited):
        await q.consume()
