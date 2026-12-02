"""Phase D — STRAT (multi-leg math, templates, analysis), paper options (requirements, combo fills on fresh quotes,
expiration) and BACKTEST (indicators, next-open execution, costs, statistics). No network."""
import json
import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from app.core.db import get_db
from app.core.models import DataUnavailable, NotFound
from app.providers.registry import P
from app.services import backtest as BT
from app.services import paper as PA
from app.services import paper_options as PO
from app.services import strat as S

NY = ZoneInfo("America/New_York")
OPEN = datetime(2026, 12, 1, 11, 0, tzinfo=NY)
CLOSED = datetime(2026, 12, 1, 18, 0, tzinfo=NY)


def L(kind, side, qty, strike=None, price=0.0, expiry="2026-12-18", **kw):
    return {"kind": kind, "side": side, "qty": qty, "strike": strike, "price": price, "expiry": None if kind == "stock" else expiry, **kw}


# ================================================================== STRAT math
def test_long_call_unlimited_profit_and_breakeven():
    st = S.expiry_stats([L("call", "buy", 1, 100, 5)])
    assert st["max_profit"] == math.inf and st["max_loss"] == pytest.approx(-500) and st["breakevens"] == [105]


def test_short_put_bounded_loss():
    st = S.expiry_stats([L("put", "sell", 2, 50, 1.5)])
    assert st["max_profit"] == pytest.approx(300) and st["max_loss"] == pytest.approx(-(50 - 1.5) * 200) and st["breakevens"] == [48.5]


def test_iron_condor():
    legs = [L("put", "buy", 1, 90, 0.5), L("put", "sell", 1, 95, 1.5), L("call", "sell", 1, 105, 1.4), L("call", "buy", 1, 110, 0.4)]
    st = S.expiry_stats(legs)
    credit = (1.5 + 1.4 - 0.5 - 0.4) * 100
    assert S.net_cost(legs) == pytest.approx(-credit)
    assert st["max_profit"] == pytest.approx(credit) and st["max_loss"] == pytest.approx(credit - 500)
    assert st["breakevens"] == [pytest.approx(93.0), pytest.approx(107.0)]


def test_butterfly_and_straddle():
    fly = [L("call", "buy", 1, 95, 7), L("call", "sell", 2, 100, 4), L("call", "buy", 1, 105, 2)]
    st = S.expiry_stats(fly)
    assert st["max_loss"] == pytest.approx(-100) and st["max_profit"] == pytest.approx(400) and st["breakevens"] == [96, 104]
    sd = S.expiry_stats([L("call", "buy", 1, 100, 3), L("put", "buy", 1, 100, 2)])
    assert sd["max_profit"] == math.inf and sd["max_loss"] == pytest.approx(-500) and sd["breakevens"] == [95, 105]


def test_covered_call_and_stock_only():
    cc = [L("stock", "buy", 100, None, 100), L("call", "sell", 1, 105, 2)]
    st = S.expiry_stats(cc)
    assert st["max_profit"] == pytest.approx((105 - 100 + 2) * 100) and st["max_loss"] == pytest.approx(-(100 - 2) * 100)
    assert st["breakevens"] == [98]
    so = S.expiry_stats([L("stock", "sell", 10, None, 50)])
    assert so["max_loss"] == -math.inf and so["max_profit"] == pytest.approx(500) and so["breakevens"] == [50]


def test_entry_price_modes_and_missing_quotes():
    assert S.entry_price({"kind": "call", "side": "buy", "bid": 1.0, "ask": 1.2}, "natural") == (1.2, "natural")
    assert S.entry_price({"kind": "call", "side": "sell", "bid": 1.0, "ask": 1.2}, "natural") == (1.0, "natural")
    assert S.entry_price({"kind": "put", "side": "buy", "bid": 1.0, "ask": 1.2}, "mid")[0] == pytest.approx(1.1)
    assert S.entry_price({"kind": "put", "side": "buy", "bid": 0, "ask": 1.2, "last": 1.1}, "mid") == (None, "no two-sided quote")
    assert S.entry_price({"kind": "stock", "side": "buy", "bid": None, "ask": None, "last": 50}, "mid")[0] == 50


def test_lognormal_and_probability_of_profit():
    S0, T, sig, r = 100.0, 0.5, 0.3, 0.04
    median = S0 * math.exp((r - 0.5 * sig ** 2) * T)
    assert S.lognormal_cdf(median, S0, T, sig, r, 0) == pytest.approx(0.5)
    long_call = [L("call", "buy", 1, 100, 5)]
    pop = S.prob_of_profit(long_call, S0, T, sig, r, 0)
    assert pop == pytest.approx(1 - S.lognormal_cdf(105, S0, T, sig, r, 0))
    short_call = [L("call", "sell", 1, 100, 5)]
    assert pop + S.prob_of_profit(short_call, S0, T, sig, r, 0) == pytest.approx(1.0)


def test_net_greeks_cancel_and_stock_delta():
    now = datetime(2026, 12, 1, 15, tzinfo=timezone.utc)
    legs = [L("call", "buy", 1, 100, 3, iv=0.3, r=0.04), L("call", "sell", 1, 100, 3, iv=0.3, r=0.04)]
    g = S.net_greeks(legs, 100, now)
    assert all(abs(v) < 1e-9 for v in g.values())
    assert S.net_greeks([L("stock", "buy", 100, None, 100)], 100, now)["delta"] == 100
    assert S.net_greeks([L("call", "buy", 1, 100, 3, iv=None, r=0.04)], 100, now) is None


def test_templates_symmetric_wings_and_errors():
    ks = [80, 85, 90, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 110, 115, 120]
    ic = S.template_legs("iron_condor", 100.3, ks, "2026-12-18", width=2)
    lp, sp, sc, lc = [l["strike"] for l in ic]
    assert sp - lp == lc - sc and lp < sp < 100.3 < sc < lc
    fly = S.template_legs("butterfly", 100.3, ks, "2026-12-18", width=1)
    assert [l["strike"] for l in fly] == [99, 100, 101] and fly[1]["qty"] == 2
    with pytest.raises(S.StratError):
        S.template_legs("calendar", 100, ks, "2026-12-18", "2026-12-11")
    with pytest.raises(S.StratError):
        S.template_legs("iron_condor", 100, [99, 100, 101], "2026-12-18")
    cc = S.template_legs("covered_call", 100.3, ks, "2026-12-18")
    assert cc[0] == {"kind": "stock", "side": "buy", "qty": 100, "strike": None, "expiry": None} and cc[1]["strike"] > 100.3


def fake_chain(exp, spot=100.0, quotes=None):
    quotes = quotes or {}
    rows = []
    for k in (90, 95, 100, 105, 110):
        row = {"strike": float(k)}
        for kind in ("call", "put"):
            intr = max(0.0, spot - k if kind == "call" else k - spot)
            tv = max(0.3, 2.0 - 0.15 * abs(k - spot))          # time value shrinking away from the money
            bid, ask = quotes.get((kind, k), (round(intr + tv - 0.1, 2), round(intr + tv + 0.1, 2)))
            row[kind] = {"contract": f"TST{exp[2:4]}{exp[5:7]}{exp[8:]}{'C' if kind == 'call' else 'P'}{int(k * 1000):08d}", "strike": float(k),
                         "bid": bid, "ask": ask, "last": (bid or 0) + 0.1, "iv": 0.3, "oi": 10, "volume": 1,
                         "last_trade": datetime.now(timezone.utc).isoformat()}
        rows.append(row)
    return {"symbol": "TST", "expiration": exp, "expirations": ["2026-12-18", "2027-01-15"], "spot": spot, "spot_meta": {"source": "TEST"},
            "rows": rows, "model": {"r": 0.04, "r_source": "test", "q": 0.0, "q_source": "test", "T_years": 0.05}, "meta": {"source": "TEST"}}


@pytest.fixture
def chains(monkeypatch):
    overrides = {}

    async def oc(symbol, exp=None):
        exp = exp or "2026-12-18"
        if symbol == "NOOPT":
            raise DataUnavailable(f"option expirations {symbol}", [NotFound("Yahoo (yfinance)", "no listed options").as_attempt()])
        return fake_chain(exp, quotes=overrides.get(exp))
    monkeypatch.setattr(S, "option_chain", oc)
    return overrides


async def test_analyze_single_expiry(chains):
    legs = [{"kind": "put", "side": "sell", "qty": 1, "strike": 100, "expiry": "2026-12-18"}, {"kind": "put", "side": "buy", "qty": 1, "strike": 95, "expiry": "2026-12-18"}]
    a = await S.analyze("TST", legs, "natural", now=datetime(2026, 12, 1, 16, tzinfo=timezone.utc))
    # natural entry: sell the 100 put at its bid, buy the 95 put at its ask
    p100, p95 = a["legs"][0], a["legs"][1]
    assert a["net"] == pytest.approx((-p100["bid"] + p95["ask"]) * 100)
    assert a["max_loss"] is not None and a["breakevens"] and 0 <= a["pop"] <= 1
    assert len(a["grid"]) == len(a["expiry_curve"]) == len(a["today"])
    assert a["legs"][0]["contract"].startswith("TST261218P")


async def test_analyze_calendar_is_today_only(chains):
    legs = [{"kind": "call", "side": "sell", "qty": 1, "strike": 100, "expiry": "2026-12-18"}, {"kind": "call", "side": "buy", "qty": 1, "strike": 100, "expiry": "2027-01-15"}]
    a = await S.analyze("TST", legs, "mid", now=datetime(2026, 12, 1, 16, tzinfo=timezone.utc))
    assert not a["single_expiry"] and a["expiry_curve"] is None and a["max_profit"] is None and "today" in a["multi_expiry_note"]
    assert a["today"] is not None


async def test_analyze_missing_quote_shows_nothing_invented(chains):
    chains["2026-12-18"] = {("call", 105): (0, 0)}
    a = await S.analyze("TST", [{"kind": "call", "side": "buy", "qty": 1, "strike": 105, "expiry": "2026-12-18"}], "mid")
    assert "No usable quote" in a["error"] and "net" not in a


async def test_analyze_validation_and_unlisted(chains):
    with pytest.raises(S.StratError):
        await S.analyze("TST", [{"kind": "call", "side": "buy", "qty": 1.5, "strike": 100, "expiry": "2026-12-18"}])
    with pytest.raises(S.StratError):
        await S.analyze("TST", [{"kind": "call", "side": "buy", "qty": 1, "strike": 101, "expiry": "2026-12-18"}])
    with pytest.raises(DataUnavailable):
        await S.analyze("NOOPT", [{"kind": "call", "side": "buy", "qty": 1, "strike": 100, "expiry": "2026-12-18"}])


# ================================================================== paper options: pure rules
def test_parse_occ():
    assert PO.parse_occ("SPY261218P00739000") == {"underlying": "SPY", "expiry": "2026-12-18", "kind": "put", "strike": 739.0}
    assert PO.parse_occ("BRK.B270115C00450500")["strike"] == 450.5
    with pytest.raises(PO.ComboError):
        PO.parse_occ("AAPL")


def O(contract, kind, strike, qty, expiry="2026-12-18", u="TST"):
    return {"contract": contract, "underlying": u, "kind": kind, "strike": strike, "expiry": expiry, "qty": qty}


def test_requirements():
    vert = [O("a", "put", 100, -2), O("b", "put", 95, 2)]
    assert PO.underlying_requirement(vert, 0, 100, {})["requirement"] == pytest.approx(1000)       # width × 100 × 2
    assert PO.underlying_requirement([O("a", "put", 50, -1)], 0, 60, {})["requirement"] == pytest.approx(5000)  # cash-secured
    cc = PO.underlying_requirement([O("c", "call", 105, -1)], 100, 100, {})
    assert cc["requirement"] == 0 and cc["uncovered_calls"] == 0
    ic = [O("1", "put", 90, 1), O("2", "put", 95, -1), O("3", "call", 105, -1), O("4", "call", 115, 1)]
    assert PO.underlying_requirement(ic, 0, 100, {})["requirement"] == pytest.approx(1000)        # wider side only
    naked = PO.underlying_requirement([O("c", "call", 110, -1)], 0, 100, {"c": 1.5})
    assert naked["uncovered_calls"] == 1 and naked["requirement"] == pytest.approx(100 * (max(20 - 10, 10) + 1.5))
    assert PO.underlying_requirement([O("c", "call", 110, -1)], 0, None, {})["requirement"] is None
    rev_cal = [O("near", "call", 100, 1, "2026-12-18"), O("far", "call", 100, -1, "2027-01-15")]
    assert PO.underlying_requirement(rev_cal, 0, 100, {})["uncovered_calls"] == 1                  # long expires first: no cover
    cal = [O("near", "call", 100, -1, "2026-12-18"), O("far", "call", 100, 1, "2027-01-15")]
    assert PO.underlying_requirement(cal, 0, 100, {})["requirement"] == 0
    assert PO.underlying_requirement([O("x", "call", 100, 3)], 0, 100, {})["requirement"] == 0


def test_overlay_cash_account_rejects_uncovered_calls():
    rows = [{**O("c", "call", 110, -1), "avg_cost": 1.0}]
    ov = PO.option_overlay("cash", rows, {}, {"c": 2.0}, {"TST": 100})
    assert ov["errors"] and ov["short_value"] == pytest.approx(200)
    ov_m = PO.option_overlay("margin", rows, {}, {"c": 2.0}, {"TST": 100})
    assert not ov_m["errors"] and ov_m["requirement"] > 0
    assert PO.option_overlay("cash", rows, {}, {"c": None}, {})["unpriced"] == ["c"]


def test_net_position():
    assert PO.net_position(0, 0, 2, 1.5) == (2, 1.5, 0.0)
    assert PO.net_position(2, 1.0, 2, 2.0) == (4, 1.5, 0.0)
    assert PO.net_position(4, 1.5, -1, 2.0) == (3, 1.5, 0.5)
    q, a, r = PO.net_position(2, 1.0, -3, 1.5)
    assert (q, a, r) == (-1, 1.5, 1.0)                     # closed 2 (+0.5 each), opened 1 short at 1.5
    assert PO.net_position(-2, 3.0, 2, 1.0) == (0.0, 0.0, 4.0)


def mark(bid, ask, age=10, last=None):
    return PO.Mark(bid, ask, last, None, datetime.now(timezone.utc) - timedelta(seconds=age))


def test_evaluate_combo_rules():
    legs = [{"kind": "put", "side": "sell", "ratio": 1, "contract": "S"}, {"kind": "put", "side": "buy", "ratio": 1, "contract": "B"}]
    now = datetime.now(timezone.utc)
    marks = {"S": mark(2.0, 2.2), "B": mark(0.9, 1.0)}
    order = {"underlying": "TST", "order_type": "market", "limit_net": None}
    assert "regular session" in PO.evaluate_combo(order, legs, marks, None, now, "closed").reason
    ev = PO.evaluate_combo(order, legs, marks, None, now, "regular")
    assert ev.action == "fill" and ev.prices == [2.0, 1.0] and ev.natural == pytest.approx(-1.0)
    lim = {**order, "order_type": "limit", "limit_net": -1.10}
    assert PO.evaluate_combo(lim, legs, marks, None, now, "regular").action == "wait"        # wants a bigger credit
    assert PO.evaluate_combo({**lim, "limit_net": -0.95}, legs, marks, None, now, "regular").action == "fill"
    stale = {"S": mark(2.0, 2.2, age=300), "B": mark(0.9, 1.0)}
    assert "older than 2 min" in PO.evaluate_combo(order, legs, stale, None, now, "regular").reason
    one_sided = {"S": mark(0, 2.2), "B": mark(0.9, 1.0)}
    assert "two-sided" in PO.evaluate_combo(order, legs, one_sided, None, now, "regular").reason
    assert "waiting for a quote" in PO.evaluate_combo(order, legs, {"S": marks["S"]}, None, now, "regular").reason


# ================================================================== paper options: engine end to end
@pytest.fixture
async def opt_env(monkeypatch):
    PO._marks.clear()
    PO._spots.clear()
    PO._last_fetch.clear()

    async def no_refresh(*a, **k):
        return []
    monkeypatch.setattr(PO, "refresh", no_refresh)

    async def quotes(syms):
        return {s: PA.PQ(symbol=s, last=100.0, last_time=datetime.now(timezone.utc), last_source="TEST", bid=99.9, ask=100.1,
                         ba_time=datetime.now(timezone.utc), ba_source="TEST") for s in syms}
    monkeypatch.setattr(PA, "get_quotes", quotes)
    aid = await PA.create_account("Opt", 10_000.0, "cash")
    yield aid
    PO._marks.clear()


async def put_combo(aid, legs, order_type="market", limit_net=None, qty=1, tif="DAY", now=None):
    return await get_db().execute(
        "INSERT INTO paper_combo_orders(account_id, underlying, legs, quantity, order_type, limit_net, tif, session_date, status, reason) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)", (aid, "TST", json.dumps(legs), qty, order_type, limit_net, tif,
                                       PA.session_date_for(now or datetime.now(timezone.utc), False), "working", "submitted"))


SPREAD = [{"kind": "put", "side": "sell", "ratio": 1, "contract": "TST261218P00100000", "strike": 100.0, "expiry": "2026-12-18"},
          {"kind": "put", "side": "buy", "ratio": 1, "contract": "TST261218P00095000", "strike": 95.0, "expiry": "2026-12-18"}]


async def test_engine_fills_combo_and_records_quotes(opt_env):
    aid = opt_env
    now = datetime.now(timezone.utc)
    PO._marks["TST261218P00100000"] = PO.Mark(2.0, 2.2, 2.1, None, now)
    PO._marks["TST261218P00095000"] = PO.Mark(0.9, 1.0, 0.95, None, now)
    cid = await put_combo(aid, SPREAD, qty=2)
    fills = await PO.engine.process(now=_regular_now(now))
    assert len(fills) == 1 and fills[0]["net"] == pytest.approx(-1.0)
    acc = await PA.get_account(aid)
    assert acc["cash"] == pytest.approx(10_000 + 200)                         # 2 × $1.00 credit × 100
    pos = {p["contract"]: p for p in await PO.option_positions(aid)}
    assert pos["TST261218P00100000"]["qty"] == -2 and pos["TST261218P00095000"]["qty"] == 2
    fl = await get_db().fetchall("SELECT * FROM paper_fills WHERE combo_id=?", (cid,))
    assert len(fl) == 2 and "delayed" in json.loads(fl[0]["quote"])["delay"]
    view = await PA.account_view(aid)
    assert view["option_requirement"] == pytest.approx(1000) and view["buying_power"] == pytest.approx(10_200 - 1000)
    assert view["equity"] == pytest.approx(10_200 + 2 * 100 * 0.95 - 2 * 100 * 2.1)


def _regular_now(now):
    """A 'now' inside today's regular session if today is a trading day, else the next weekday 11:00 NY."""
    d = now.astimezone(NY).date()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    t = datetime(d.year, d.month, d.day, 11, 0, tzinfo=NY)
    # keep marks fresh relative to this 'now'
    for m in PO._marks.values():
        m.fetched = t.astimezone(timezone.utc) - timedelta(seconds=5)
    return t.astimezone(timezone.utc)


async def test_engine_rejects_when_cash_cannot_cover_requirement(opt_env):
    aid = opt_env
    now = datetime.now(timezone.utc)
    PO._marks["TST261218P00100000"] = PO.Mark(2.0, 2.2, 2.1, None, now)
    PO._marks["TST261218P00095000"] = PO.Mark(0.9, 1.0, 0.95, None, now)
    cid = await put_combo(aid, SPREAD, qty=30)                             # needs $15,000 requirement
    await PO.engine.process(now=_regular_now(now))
    c = await PO.get_combo(cid)
    assert c["status"] == "rejected" and "insufficient cash" in c["reason"]
    assert await PO.option_positions(aid) == []


async def test_engine_waits_outside_session_and_day_orders_expire(opt_env):
    aid = opt_env
    PO._marks["TST261218P00100000"] = PO.Mark(2.0, 2.2, 2.1, None, datetime.now(timezone.utc))
    PO._marks["TST261218P00095000"] = PO.Mark(0.9, 1.0, 0.95, None, datetime.now(timezone.utc))
    sat = datetime(2026, 12, 5, 12, tzinfo=NY).astimezone(timezone.utc)
    cid = await put_combo(aid, SPREAD, now=sat)
    await PO.engine.process(now=sat)
    c = await PO.get_combo(cid)
    assert c["status"] == "working" and "regular session" in c["reason"]
    later = datetime(2026, 12, 7, 17, tzinfo=NY).astimezone(timezone.utc)   # after Monday's close
    await PO.engine.process(now=later)
    assert (await PO.get_combo(cid))["status"] == "expired"


async def test_expiration_cash_settles_at_intrinsic(opt_env, monkeypatch):
    aid = opt_env
    db = get_db()
    await db.execute("INSERT INTO paper_option_positions(account_id, contract, underlying, kind, strike, expiry, qty, avg_cost) VALUES(?,?,?,?,?,?,?,?)",
                     (aid, "TST261218P00100000", "TST", "put", 100.0, "2026-12-18", -1, 2.0))
    await db.execute("INSERT INTO paper_option_positions(account_id, contract, underlying, kind, strike, expiry, qty, avg_cost) VALUES(?,?,?,?,?,?,?,?)",
                     (aid, "TST261218C00110000", "TST", "call", 110.0, "2026-12-18", 1, 0.5))
    closes = {}

    async def dc(symbol, span="5Y"):
        return closes
    monkeypatch.setattr("app.services.tools.daily_closes", dc)
    after = datetime(2026, 12, 18, 17, 0, tzinfo=NY).astimezone(timezone.utc)
    assert await PO.process_expirations(after) == []                       # official close not published yet → wait
    closes["2026-12-18"] = 97.0
    done = await PO.process_expirations(after)
    assert {d["contract"] for d in done} == {"TST261218P00100000", "TST261218C00110000"}
    acc = await PA.get_account(aid)
    assert acc["cash"] == pytest.approx(10_000 - 300)                       # short put assigned: pays (100 − 97) × 100
    ev = await db.fetchall("SELECT * FROM paper_events WHERE kind='option_expiration' ORDER BY symbol")
    put_ev = next(e for e in ev if e["symbol"] == "TST261218P00100000")
    assert json.loads(put_ev["details"])["realized"] == pytest.approx((2.0 - 3.0) * 100)
    assert await PO.option_positions(aid) == []
    assert await PO.process_expirations(after) == []                       # idempotent


async def test_stock_buying_power_respects_option_reservation(opt_env):
    aid = opt_env
    await get_db().execute("INSERT INTO paper_option_positions(account_id, contract, underlying, kind, strike, expiry, qty, avg_cost) VALUES(?,?,?,?,?,?,?,?)",
                           (aid, "TST261218P00095000", "TST", "put", 95.0, "2099-12-18", -1, 2.0))
    PO._marks["TST261218P00095000"] = PO.Mark(1.0, 1.2, 1.1, None, datetime.now(timezone.utc))
    pv = await PA.preview(aid, {"symbol": "TST", "side": "buy", "qty": 20, "order_type": "market"}, now=OPEN)
    assert any("reserved for option positions" in e for e in pv["errors"])  # $10k cash − $9.5k reserved


# ================================================================== BACKTEST
def test_indicators():
    assert BT.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    e = BT.ema([1, 2, 3, 4, 5], 3)
    assert e[:2] == [None, None] and e[2] == pytest.approx(2.0) and e[3] == pytest.approx(3.0)
    assert BT.rsi(list(range(1, 30)), 14)[14] == 100.0
    r = BT.rsi([10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11], 14)
    assert r[14] == pytest.approx(50.0, abs=5)
    mid, up, lo = BT.bollinger([1, 1, 1, 1, 5], 5, 2)
    assert mid[4] == pytest.approx(1.8) and up[4] == pytest.approx(1.8 + 2 * 1.6) and lo[4] == pytest.approx(1.8 - 2 * 1.6)


def test_single_signals_crossover_and_rsi():
    closes = [10] * 5 + [11, 12, 13, 14, 15] + [14, 13, 12, 11, 10, 9, 8]
    sig = BT.single_signals("sma_cross", closes, {"fast": 2, "slow": 4}, long_short=False)
    states = [s for s in sig if s is not None]
    assert states[0] in (0, 1) and 1 in states and states[-1] == 0
    assert all(a != b for a, b in zip(states, states[1:]))              # only changes are emitted
    with pytest.raises(BT.BacktestError):
        BT.single_signals("sma_cross", closes, {"fast": 5, "slow": 3}, False)
    with pytest.raises(BT.BacktestError):
        BT.single_signals("rsi", closes, {"lower": 60, "exit": 50, "upper": 70}, False)


def test_simulate_executes_next_open_with_costs():
    dates = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]
    opens = {"X": [100.0, 101.0, 102.0, 103.0]}
    closes = {"X": [100.5, 101.5, 102.5, 103.5]}
    targets = [{"X": 1.0}, None, {"X": 0.0}, None]                        # buy at close of day 0, sell at close of day 2
    sim = BT.simulate(dates, opens, closes, targets, 10_000, commission_bps=10, slippage_bps=20, sizing={"kind": "all_in"})
    tr = sim["trades"][0]
    buy_px = 101.0 * 1.002
    assert tr["entry_date"] == "2026-01-06" and tr["entry_price"] == pytest.approx(buy_px)   # next open, not the signal close
    qty = math.floor(10_000 / (buy_px * 1.001))
    assert tr["qty"] == qty and tr["exit_date"] == "2026-01-08" and tr["exit_price"] == pytest.approx(103.0 * 0.998)
    fees = qty * buy_px * 0.001 + qty * 103.0 * 0.998 * 0.001
    assert tr["pnl"] == pytest.approx((103.0 * 0.998 - buy_px) * qty - fees)
    assert sim["curve"][-1][1] == pytest.approx(10_000 + tr["pnl"])
    assert sim["curve"][0][1] == 10_000                                     # nothing traded on the signal day


def test_simulate_last_day_signal_not_executed_and_short_side():
    dates = ["2026-01-05", "2026-01-06"]
    sim = BT.simulate(dates, {"X": [10.0, 10.0]}, {"X": [10.0, 10.0]}, [None, {"X": 1.0}], 1000, 0, 0, {"kind": "all_in"})
    assert sim["trades"] == [] and sim["exposure_pct"] == 0
    s2 = BT.simulate(["2026-01-05", "2026-01-06", "2026-01-07"], {"X": [10.0, 10.0, 8.0]}, {"X": [10.0, 9.0, 8.0]},
                     [{"X": -1.0}, None, None], 1000, 0, 0, {"kind": "pct", "value": 50})
    t = s2["trades"][0]
    assert t["side"] == "short" and t["open"] and t["qty"] == 50 and t["unrealized"] == pytest.approx(100)


def test_stats():
    curve = [("2025-01-01", 100.0), ("2025-07-01", 120.0), ("2025-10-01", 90.0), ("2026-01-01", 125.0)]
    st = BT.stats(curve, 0.0, [{"pnl": 10}, {"pnl": -5}, {"pnl": 20, "open": True}], 50.0)
    assert st["total_return_pct"] == pytest.approx(25.0)
    assert st["cagr_pct"] == pytest.approx((1.25 ** (365.25 / 365) - 1) * 100)
    assert st["max_drawdown_pct"] == pytest.approx(-25.0) and st["max_dd_peak"] == "2025-07-01" and st["max_dd_trough"] == "2025-10-01"
    assert st["max_dd_duration_days"] == (date(2026, 1, 1) - date(2025, 7, 1)).days
    assert st["trades"] == 2 and st["open_trades"] == 1 and st["win_rate_pct"] == 50.0
    assert BT.stats(curve, None, [], 0)["sharpe"] is None


def test_rebalance_and_momentum_signals():
    dates = ["2026-01-29", "2026-01-30", "2026-02-02", "2026-03-31", "2026-04-01"]
    closes = {"A": [1.0] * 5, "B": [1.0] * 5}
    sig = BT.multi_signals("rebalance", dates, closes, {"weights": {"A": 60, "B": 40}, "freq": "quarterly"}, False)
    assert sig[0] == {"A": 0.6, "B": 0.4} and sig[3] == {"A": 0.6, "B": 0.4} and sig[1] is None
    d2 = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(40)]
    c2 = {"UP": [100 + i for i in range(40)], "DN": [100 - i for i in range(40)]}
    m = BT.multi_signals("momentum", d2, c2, {"lookback": 20, "skip": 2, "top_n": 1}, False)
    month_end = d2.index("2025-01-31")
    assert m[month_end] == {"UP": 1.0, "DN": 0.0}


async def test_run_validation_and_missing_history(monkeypatch):
    with pytest.raises(BT.BacktestError):
        await BT.run({"strategy": "sma_cross", "tickers": ["A", "B"]})
    with pytest.raises(BT.BacktestError):
        await BT.run({"strategy": "nope", "tickers": ["A"]})

    async def bars(symbol, adjusted, years):
        raise DataUnavailable(f"price history {symbol}", [NotFound("Yahoo (yfinance)", f"no price history for {symbol}").as_attempt()])
    monkeypatch.setattr(BT, "bars", bars)
    with pytest.raises(DataUnavailable):
        await BT.run({"strategy": "buy_hold", "tickers": ["ZZZZFAKE1"], "years": 1})


async def test_run_end_to_end_with_benchmark_and_tbill(monkeypatch):
    days = []
    d = date.today() - timedelta(days=800)
    while d <= date.today():
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)

    async def bars(symbol, adjusted, years):
        k = 1.0005 if symbol == "SPY" else 1.001
        return [{"d": x, "o": 100 * k ** i, "c": 100 * k ** i * 1.0001} for i, x in enumerate(days)], {"source": "TEST"}

    async def tb(start, end):
        return 0.04, "test T-bill"
    monkeypatch.setattr(BT, "bars", bars)
    monkeypatch.setattr(BT, "tbill_rate", tb)
    r = await BT.run({"strategy": "buy_hold", "tickers": ["TST"], "years": 2, "commission_bps": 1, "slippage_bps": 1})
    assert r["simulated"] and r["stats"]["cagr_pct"] > r["benchmark_stats"]["cagr_pct"] > 0
    assert r["stats"]["trades"] == 0 and r["stats"]["open_trades"] == 1 and r["stats"]["exposure_pct"] > 95
    assert any("Dividends are EXCLUDED" in w for w in r["warnings"]) and any("Survivorship" in w for w in r["warnings"])
    assert r["stats"]["sharpe"] is not None and r["rf_note"] == "test T-bill"


# ================================================================== yield curve fallback (used by the options model)
@respx.mock
async def test_curve_falls_back_to_fred_h15_when_treasury_download_fails():
    from app.providers.fred import FRED
    from app.core.ratelimit import TokenBucket
    from app.services.monitors import curve
    P.fred = FRED(key="")
    P.fred.bucket = TokenBucket("FRED", rate=1000, per=1, capacity=1000)   # real limiter paces 24 requests over ~8 s
    respx.get(url__startswith="https://home.treasury.gov").mock(return_value=httpx.Response(404, text="<html>404</html>"))
    y = date.today().year

    def csv_for(request):
        sid = request.url.params["id"]
        val = {"DGS10": 4.9, "DGS2": 4.7}.get(sid, 4.5)
        return httpx.Response(200, text=f"observation_date,{sid}\n{y - 1}-12-31,{val - 0.1}\n{y}-11-30,{val}\n", headers={"content-type": "application/csv"})
    respx.get(url__startswith="https://fred.stlouisfed.org/graph/fredgraph.csv").mock(side_effect=csv_for)
    c = await curve()
    assert c["latest"]["date"] == f"{y}-11-30" and c["latest"]["yields"]["10 Yr"] == 4.9
    assert c["latest"]["yields"]["2 Mo"] is None and "H.15" in c["meta"]["source"]


def test_price_grid_follows_implied_move_and_covers_strikes():
    g = S.price_grid(100, [98, 102], sigma=0.2, T=1 / 52)
    assert 93 < g[0] < 97 and 103 < g[-1] < 107 and 100 in g and 98 in g
    wide = S.price_grid(100, [50, 150], sigma=0.2, T=1 / 52)
    assert wide[0] <= 50 and wide[-1] >= 150
    assert S.price_grid(100, [], sigma=None, T=None)[0] == pytest.approx(75)
