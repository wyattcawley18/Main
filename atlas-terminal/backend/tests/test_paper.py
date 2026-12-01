"""Phase A — paper trading: fills only on real, fresh quotes; order types; brackets; cash/margin rules;
expiry; fees; corporate actions; reset. Quotes and the clock are injected (no network)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.core.db import get_db
from app.services import paper as PA

NY = ZoneInfo("America/New_York")
OPEN = datetime(2026, 12, 1, 11, 0, tzinfo=NY)        # Tuesday, regular session
PRE = datetime(2026, 12, 1, 8, 0, tzinfo=NY)
SAT = datetime(2026, 12, 5, 11, 0, tzinfo=NY)


class Quotes:
    def __init__(self):
        self.q: dict[str, PA.PQ] = {}

    def set(self, sym, last, bid=None, ask=None, at=None, age=0, pre=None, prev=None):
        at = at or OPEN
        t = at - timedelta(seconds=age)
        self.q[sym] = PA.PQ(symbol=sym, last=last, last_time=t, last_source="TEST", last_freshness="REAL-TIME",
                            bid=bid, ask=ask, ba_time=t if bid else None, ba_source="TEST" if bid else None,
                            prev_close=prev, pre_price=pre, pre_time=t if pre else None)

    async def __call__(self, syms):
        return {s: self.q[s] for s in syms if s in self.q}


@pytest.fixture
async def env(monkeypatch):
    q = Quotes()
    monkeypatch.setattr(PA, "get_quotes", q)
    sent = []

    async def bc(p):
        sent.append(p)
    PA.engine.broadcast = bc
    PA.engine._last_corp = 1e18          # corporate actions only when a test asks
    PA.engine._last_snapshot = 0
    aid = await PA.create_account("Test", 100_000, "cash")
    return q, aid, sent


async def order(aid, now, **o):
    return await PA.submit(aid, {"symbol": "AAA", "side": "buy", "order_type": "market", "qty": 10, **o}, now=now)


async def test_market_buy_fills_at_ask_and_records_quote(env):
    q, aid, sent = env
    q.set("AAA", 100.0, bid=99.9, ask=100.1)
    o = await order(aid, OPEN)
    assert o["status"] == "filled" and o["fill_price"] == 100.1
    acc = await PA.get_account(aid)
    assert acc["cash"] == pytest.approx(100_000 - 1001.0)
    f = (await PA.fills(aid))[0]
    assert f["quote"]["ask"] == 100.1 and f["quote"]["last_source"] == "TEST"
    assert sent and sent[-1]["fill"]["price"] == 100.1


async def test_no_bid_ask_fills_at_last_flagged(env):
    q, aid, _ = env
    q.set("AAA", 50.0)
    o = await order(aid, OPEN)
    assert o["fill_price"] == 50.0 and "no bid/ask" in o["reason"]


async def test_stale_quote_never_fills(env):
    q, aid, _ = env
    q.set("AAA", 50.0, 49.9, 50.1, age=300)
    o = await order(aid, OPEN)
    assert o["status"] == "working" and "stale" in o["reason"]
    q.set("AAA", 51.0, 50.9, 51.1, at=OPEN + timedelta(minutes=5))
    await PA.engine.process(now=OPEN + timedelta(minutes=5))
    assert (await PA.get_order(o["id"]))["fill_price"] == 51.1


async def test_closed_market_queues_until_open(env):
    q, aid, _ = env
    q.set("AAA", 20.0, 19.9, 20.1, at=SAT)
    o = await order(aid, SAT)
    assert o["status"] == "working" and "market closed" in o["reason"] and o["session_date"] == "2026-12-07"
    mon = datetime(2026, 12, 7, 9, 31, tzinfo=NY)
    q.set("AAA", 21.0, 20.9, 21.1, at=mon)
    await PA.engine.process(now=mon)
    assert (await PA.get_order(o["id"]))["status"] == "filled"


async def test_limit_waits_then_fills_at_better_of_limit_and_ask(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1)
    o = await order(aid, OPEN, order_type="limit", limit_price=99.0)
    assert o["status"] == "working"
    t2 = OPEN + timedelta(minutes=1)
    q.set("AAA", 98.5, 98.4, 98.6, at=t2)
    await PA.engine.process(now=t2)
    assert (await PA.get_order(o["id"]))["fill_price"] == 98.6


async def test_stop_sell_triggers_on_last_and_fills_at_bid(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1)
    await order(aid, OPEN, qty=10)
    o = await order(aid, OPEN, side="sell", order_type="stop", stop_price=95.0)
    assert o["status"] == "working"
    t2 = OPEN + timedelta(minutes=1)
    q.set("AAA", 94.0, 93.9, 94.2, at=t2)
    await PA.engine.process(now=t2)
    o2 = await PA.get_order(o["id"])
    assert o2["fill_price"] == 93.9 and "stop 95 triggered" in o2["reason"]


async def test_stop_limit_two_stages(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1)
    o = await order(aid, OPEN, order_type="stop_limit", stop_price=105.0, limit_price=105.5)
    t2 = OPEN + timedelta(minutes=1)
    q.set("AAA", 106.0, 105.9, 106.1, at=t2)          # triggers, but ask above limit
    await PA.engine.process(now=t2)
    o2 = await PA.get_order(o["id"])
    assert o2["triggered"] == 1 and o2["status"] == "working"
    t3 = t2 + timedelta(minutes=1)
    q.set("AAA", 105.3, 105.2, 105.4, at=t3)
    await PA.engine.process(now=t3)
    assert (await PA.get_order(o["id"]))["fill_price"] == 105.4


async def test_trailing_stop_follows_high_and_triggers(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1)
    await order(aid, OPEN, qty=5)
    o = await order(aid, OPEN, side="sell", qty=5, order_type="trailing_stop", trail_percent=10)
    for i, px in enumerate([110.0, 120.0, 112.0]):
        t = OPEN + timedelta(minutes=i + 1)
        q.set("AAA", px, px - 0.1, px + 0.1, at=t)
        await PA.engine.process(now=t)
    o2 = await PA.get_order(o["id"])
    assert o2["trail_ref"] == 120.0 and o2["status"] == "working"   # stop at 108
    t = OPEN + timedelta(minutes=5)
    q.set("AAA", 107.0, 106.9, 107.1, at=t)
    await PA.engine.process(now=t)
    assert (await PA.get_order(o["id"]))["fill_price"] == 106.9


async def test_bracket_oco(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1)
    o = await order(aid, OPEN, bracket={"take_profit": 110, "stop_loss": 90})
    kids = await get_db().fetchall("SELECT * FROM paper_orders WHERE parent_id=?", (o["id"],))
    assert {k["role"]: k["status"] for k in kids} == {"take_profit": "working", "stop_loss": "working"}
    t = OPEN + timedelta(minutes=2)
    q.set("AAA", 111.0, 110.9, 111.1, at=t)
    await PA.engine.process(now=t)
    kids = {k["role"]: k for k in await get_db().fetchall("SELECT * FROM paper_orders WHERE parent_id=?", (o["id"],))}
    assert kids["take_profit"]["status"] == "filled" and kids["take_profit"]["fill_price"] == 110.9
    assert kids["stop_loss"]["status"] == "cancelled" and "OCO" in kids["stop_loss"]["reason"]
    assert await PA.positions(aid) == []


async def test_cash_account_rules(env):
    q, aid, _ = env
    q.set("AAA", 1000.0, 999.0, 1001.0)
    with pytest.raises(PA.OrderError, match="insufficient cash"):
        await order(aid, OPEN, qty=200)
    with pytest.raises(PA.OrderError, match="margin account"):
        await order(aid, OPEN, side="sell_short")
    with pytest.raises(PA.OrderError, match="exceeds long position"):
        await order(aid, OPEN, side="sell")
    with pytest.raises(PA.OrderError, match="extended-hours orders must be LIMIT"):
        await order(aid, OPEN, extended=True)


async def test_margin_short_buying_power_and_margin_call(env):
    q, aid, sent = env
    await PA.update_account(aid, "margin", None, None)
    q.set("AAA", 100.0, 99.9, 100.1)
    # Reg T: buying power = 2 x equity
    pv = await PA.preview(aid, {"symbol": "AAA", "side": "buy", "qty": 1}, now=OPEN)
    assert pv["buying_power"] == pytest.approx(200_000)
    with pytest.raises(PA.OrderError, match="insufficient buying power"):
        await order(aid, OPEN, qty=2100)
    o = await order(aid, OPEN, side="sell_short", qty=1500)
    assert o["status"] == "filled" and o["fill_price"] == 99.9
    pos = await PA.positions(aid)
    assert pos[0]["qty"] == -1500
    # price triples -> equity collapses below 30% maintenance -> flagged
    t = OPEN + timedelta(minutes=3)
    q.set("AAA", 160.0, 159.9, 160.1, at=t)
    await PA.engine.process(now=t)
    assert any(p["fill"].get("margin_call") for p in sent)
    view = await PA.account_view(aid)
    assert view["margin_call"] is True


async def test_day_order_expires_gtc_does_not(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1)
    day = await order(aid, OPEN, order_type="limit", limit_price=50)
    gtc = await order(aid, OPEN, order_type="limit", limit_price=50, tif="GTC")
    later = datetime(2026, 12, 1, 16, 1, tzinfo=NY)
    await PA.engine.process(now=later)
    assert (await PA.get_order(day["id"]))["status"] == "expired"
    assert (await PA.get_order(gtc["id"]))["status"] == "working"


async def test_regulatory_fees_and_commission(env):
    q, aid, _ = env
    await PA.update_account(aid, None, {"reg_fees": True, "commission_per_trade": 1.0}, None)
    q.set("AAA", 100.0, 100.0, 100.0)
    await order(aid, OPEN, qty=100)
    o = await order(aid, OPEN, side="sell", qty=100)
    f = [x for x in await PA.fills(aid) if x["order_id"] == o["id"]][0]
    # SEC: ceil(10,000 x 0.0000278 x 100)/100 = 0.28 ; TAF: 100 x 0.000166 = 0.02
    assert f["commission"] == 1.0 and f["fees"] == pytest.approx(0.30)
    assert f["realized"] == 0


async def test_dollar_amount_converts_to_whole_shares(env):
    q, aid, _ = env
    q.set("AAA", 333.0, 332.9, 333.1)
    o = await PA.submit(aid, {"symbol": "AAA", "side": "buy", "amount": 1000}, now=OPEN)
    assert o["qty"] == 3


async def test_extended_hours_limit_uses_premarket_price(env):
    q, aid, _ = env
    q.set("AAA", 100.0, 100.4, 100.6, at=PRE, pre=100.5)
    o = await order(aid, PRE, order_type="limit", limit_price=101, extended=True)
    assert o["status"] == "filled" and o["fill_price"] == 100.6
    q2 = await order(aid, PRE, order_type="limit", limit_price=101)        # not extended -> waits for open
    assert q2["status"] == "working" and "regular session only" in q2["reason"]


async def test_dividends_and_splits(env, monkeypatch):
    q, aid, _ = env
    q.set("AAA", 100.0, 99.9, 100.1, at=OPEN)
    await order(aid, OPEN, qty=10)
    await get_db().execute("UPDATE paper_positions SET opened=? WHERE account_id=?", ((OPEN - timedelta(days=30)).timestamp(), aid))

    async def divs(sym):
        return [{"ex_date": "2026-11-20", "pay_date": "2026-12-10", "amount": 0.5, "source": "TEST"},
                {"ex_date": "2026-11-25", "pay_date": None, "amount": 0.1, "source": "TEST-exonly"}]

    async def splits(sym):
        return [{"date": "2026-11-28", "ratio": 2.0}]
    monkeypatch.setattr(PA, "_dividends", divs)
    monkeypatch.setattr(PA, "_splits", splits)
    cash0 = (await PA.get_account(aid))["cash"]
    await PA.process_corporate_actions(OPEN)
    ev = {e["kind"] + e["effective"]: e for e in await PA.events(aid) if e["kind"] == "dividend"}
    assert ev["dividend2026-12-10"]["status"] == "pending"           # pay date in the future
    assert ev["dividend2026-11-25"]["status"] == "done"              # ex-date only -> credited, flagged
    assert "pay date unavailable" in ev["dividend2026-11-25"]["details"]["note"]
    pos = (await PA.positions(aid))[0]
    assert pos["qty"] == 20 and pos["avg_cost"] == pytest.approx(50.05)
    assert (await PA.get_account(aid))["cash"] == pytest.approx(cash0 + 10 * 0.1)
    await PA.process_corporate_actions(datetime(2026, 12, 10, 12, 0, tzinfo=NY))
    assert (await PA.get_account(aid))["cash"] == pytest.approx(cash0 + 10 * 0.1 + 10 * 0.5)
    await PA.process_corporate_actions(datetime(2026, 12, 11, 12, 0, tzinfo=NY))   # idempotent
    assert (await PA.get_account(aid))["cash"] == pytest.approx(cash0 + 6.0)


async def test_reset_and_validation(env):
    q, aid, _ = env
    q.set("AAA", 10.0, 9.9, 10.1)
    await order(aid, OPEN, qty=5)
    await PA.reset_account(aid, 50_000)
    acc = await PA.get_account(aid)
    assert acc["cash"] == 50_000 and await PA.positions(aid) == [] and await PA.fills(aid) == []
    with pytest.raises(PA.OrderError):
        await order(aid, OPEN, qty=1.5)
    with pytest.raises(PA.OrderError):
        await order(aid, OPEN, order_type="limit")
    with pytest.raises(PA.OrderError):
        await order(aid, OPEN, side="buy", order_type="trailing_stop", trail_percent=5)


async def test_unknown_symbol_preview_is_na(env):
    q, aid, _ = env
    pv = await PA.preview(aid, {"symbol": "ZZZZFAKE1", "side": "buy", "qty": 1}, now=OPEN)
    assert pv["est_price"] is None and pv["errors"]


async def test_history_uses_starting_cash_and_prior_spy_close(env, monkeypatch):
    q, aid, _ = env
    acc = await PA.get_account(aid)
    created = datetime.fromtimestamp(acc["created"], tz=ZoneInfo("UTC")).astimezone(NY).date()
    prev, today = (created - timedelta(days=1)).isoformat(), created.isoformat()

    async def closes(sym, span="5Y"):
        return {prev: 100.0, today: 102.0}
    import app.services.tools as T
    monkeypatch.setattr(T, "daily_closes", closes)
    await PA._snapshot(aid, 101_000, 1_000, True, datetime.now(tz=ZoneInfo("UTC")))
    h = await PA.history(aid)
    assert h["summary"]["account_return_pct"] == pytest.approx(1.0)
    assert h["summary"]["spy_return_pct"] == pytest.approx(2.0) and h["summary"]["spy_base_day"] == prev
