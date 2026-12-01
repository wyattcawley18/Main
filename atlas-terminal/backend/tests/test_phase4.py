"""Phase 4: Black-Scholes, screener validation, correlation, portfolio P&L & risk, alerts, options chain."""
import math
from datetime import date, timedelta

import pytest

from app.core.markets import eod_meta, market_meta
from app.core.models import DataUnavailable, NotFound, Sourced, utcnow
from app.providers.registry import P
from app.services import tools as T
from app.services.blackscholes import greeks


# ------------------------------------------------------------------ Black-Scholes
def test_bs_textbook_value():
    # Hull: S=42, K=40, r=10%, sigma=20%, T=0.5 -> call 4.76, put 0.81
    c = greeks("call", 42, 40, 0.5, 0.10, 0.20)
    p = greeks("put", 42, 40, 0.5, 0.10, 0.20)
    assert c["price"] == pytest.approx(4.759, abs=1e-3) and p["price"] == pytest.approx(0.809, abs=1e-3)


def test_bs_put_call_parity_and_greek_relations():
    S, K, Tm, r, s, q = 100, 95, 0.75, 0.04, 0.3, 0.02
    c, p = greeks("call", S, K, Tm, r, s, q), greeks("put", S, K, Tm, r, s, q)
    assert c["price"] - p["price"] == pytest.approx(S * math.exp(-q * Tm) - K * math.exp(-r * Tm), abs=1e-9)
    assert c["delta"] - p["delta"] == pytest.approx(math.exp(-q * Tm), abs=1e-12)
    assert c["gamma"] == pytest.approx(p["gamma"]) and c["vega"] == pytest.approx(p["vega"])


def test_bs_invalid_inputs_return_none():
    assert greeks("call", 100, 100, 0, 0.05, 0.2) is None
    assert greeks("call", 100, 100, 1, 0.05, 0) is None


# ------------------------------------------------------------------ screener
def test_screen_criteria_validation():
    c = T.clean_criteria({"market_cap_min": "1e9", "pe_max": 20, "sector": "Technology", "exchange": "NMS", "junk": 5, "pb_min": ""})
    assert c == {"market_cap_min": 1e9, "pe_max": 20.0, "sector": "Technology", "exchange": ["NMS"]}
    with pytest.raises(ValueError):
        T.clean_criteria({"sector": "Crypto Bros"})
    with pytest.raises(ValueError):
        T.clean_criteria({"exchange": "LSE"})


# ------------------------------------------------------------------ history fakes
def _series(start_price, rets, start=date(2026, 1, 2)):
    out, p, d = {}, start_price, start
    out[d.isoformat()] = p
    for r in rets:
        d += timedelta(days=1)
        p *= (1 + r)
        out[d.isoformat()] = p
    return out


@pytest.fixture
def fake_history(monkeypatch):
    import random
    rnd = random.Random(7)
    base = [rnd.gauss(0, 0.01) for _ in range(300)]
    noise = [rnd.gauss(0, 0.01) for _ in range(300)]
    data = {
        "SPY": _series(100, base),
        "TWIN": _series(50, base),                                    # identical returns -> corr 1, beta 1
        "LEV": _series(20, [2 * r for r in base]),                    # 2x leverage -> beta 2
        "NOISE": _series(10, noise),
    }
    start = (date.today() - timedelta(days=300)).toordinal()
    shifted = {s: {date.fromordinal(start + i).isoformat(): v for i, v in enumerate(ser.values())} for s, ser in data.items()}

    async def closes(symbol, span="5Y"):
        if symbol not in shifted:
            raise DataUnavailable(f"history {symbol}", [NotFound("FMP", "not found").as_attempt()])
        return shifted[symbol]
    monkeypatch.setattr(T, "daily_closes", closes)

    async def no_rf(years):
        return 0.04, "test rate"
    monkeypatch.setattr(T, "risk_free", no_rf)
    return shifted


async def test_correlation_matrix(fake_history):
    r = await T.correlation(["SPY", "TWIN", "LEV", "NOISE", "FAKE"], "1Y")
    m = dict(zip(r["symbols"], r["matrix"]))
    i = r["symbols"].index
    assert m["SPY"][i("TWIN")] == pytest.approx(1.0, abs=1e-9)
    assert m["SPY"][i("LEV")] > 0.99
    assert abs(m["SPY"][i("NOISE")]) < 0.3
    assert "FAKE" in r["errors"] and "FAKE" not in r["symbols"]


async def test_correlation_needs_two():
    with pytest.raises(ValueError):
        await T.correlation(["AAPL"], "1Y")


# ------------------------------------------------------------------ portfolio
async def test_portfolio_pnl_weights_and_sectors(monkeypatch):
    await T.add_position("Main", "AAA", 10, 100, None)
    await T.add_position("Main", "AAA", 10, 120, None)
    await T.add_position("Main", "BBB", 5, 50, None)
    await T.add_position("Main", "ZZZ", 1, 10, None)
    P.yahoo.quotes_data = {"AAA": {"last": 110.0, "change": 2.0, "change_pct": 1.85}, "BBB": {"last": 40.0, "change": -1.0, "change_pct": -2.4}}

    async def no_finn(symbol, max_wait=2.0):
        from app.core.models import MissingKey
        raise MissingKey("Finnhub", "no key")
    monkeypatch.setattr(P.finnhub, "quote", no_finn)

    async def sector(symbol):
        return {"AAA": "Technology", "BBB": "Energy"}.get(symbol)
    monkeypatch.setattr(T, "_sector", sector)
    pf = await T.portfolio("Main")
    t = pf["totals"]
    assert t["market_value"] == pytest.approx(20 * 110 + 5 * 40)
    assert t["cost_basis"] == pytest.approx(10 * 100 + 10 * 120 + 5 * 50)      # unpriced ZZZ excluded
    assert t["day_pnl"] == pytest.approx(20 * 2 - 5)
    assert t["unpriced"] == ["ZZZ"]
    h = {x["symbol"]: x for x in pf["holdings"]}
    assert h["AAA"]["weight"] == pytest.approx(2200 / 2400 * 100) and h["ZZZ"]["weight"] is None
    assert {s["sector"] for s in pf["sectors"]} == {"Technology", "Energy"}
    zzz = next(l for l in pf["lots"] if l["symbol"] == "ZZZ")
    assert zzz["market_value"] is None and zzz["quote_error"]


async def test_portfolio_risk_beta_and_drawdown(fake_history):
    await T.add_position("R", "LEV", 100, 20, None)
    r = await T.portfolio_risk("R", "1Y", "SPY")
    assert r["beta"] == pytest.approx(2.0, rel=0.05)
    assert r["correlation"] > 0.99
    assert r["drawdown"]["max_drawdown_pct"] <= r["bench_drawdown"]["max_drawdown_pct"]   # 2x deeper
    assert r["risk_free"] == 0.04 and r["observations"] > 100


async def test_portfolio_risk_empty_is_clear_error():
    with pytest.raises(ValueError):
        await T.portfolio_risk("Nope", "1Y", "SPY")


async def test_position_validation():
    with pytest.raises(ValueError):
        await T.add_position("Main", "AAA", 0, 10, None)
    with pytest.raises(ValueError):
        await T.add_position("Main", "AAA", 1, -5, None)


# ------------------------------------------------------------------ alerts
async def test_alert_engine_fires_once_and_broadcasts(monkeypatch):
    async def ok_quote(symbol):
        return Sourced({"last": 10}, market_meta("X", utcnow(), symbol))
    monkeypatch.setattr(T, "get_quote", ok_quote)
    sent = []

    async def bc(p):
        sent.append(p)
    T.alert_engine.broadcast = bc
    await T.create_alert("AAA", "above", 105, "breakout")
    await T.create_alert("BBB", "pct_down", 3, None)
    assert T.alert_engine.symbols() == {"AAA", "BBB"}
    quotes = {"AAA": {"data": {"last": 104.0, "change_pct": 1.0}}, "BBB": {"data": {"last": 9.0, "change_pct": -2.9}}}
    await T.alert_engine(quotes)
    assert sent == []
    quotes["AAA"]["data"]["last"] = 105.5
    quotes["BBB"]["data"]["change_pct"] = -3.1
    await T.alert_engine(quotes)
    assert {p["alert"]["symbol"] for p in sent} == {"AAA", "BBB"}
    await T.alert_engine(quotes)                 # already triggered -> no repeat
    assert len(sent) == 2
    rows = await T.list_alerts()
    assert all(r["active"] == 0 and r["triggered_price"] is not None for r in rows)
    await T.rearm_alert(rows[0]["id"])
    assert len(T.alert_engine.active) == 1


async def test_alert_rejects_bad_input(monkeypatch):
    async def bad_quote(symbol):
        raise DataUnavailable("q", [NotFound("Yahoo", "no quote").as_attempt()])
    monkeypatch.setattr(T, "get_quote", bad_quote)
    with pytest.raises(ValueError):
        await T.create_alert("ZZZZFAKE1", "above", 10, None)
    with pytest.raises(ValueError):
        await T.create_alert("AAA", "sideways", 10, None)


# ------------------------------------------------------------------ options
async def test_option_chain_greeks_and_na_reasons(monkeypatch):
    exp = (date.today() + timedelta(days=30)).isoformat()

    async def exps(symbol):
        return Sourced([exp], eod_meta("Yahoo (yfinance)"))

    async def chain(symbol, e):
        legs = [{"contract": "C100", "strike": 100.0, "last": 5.0, "bid": 4.9, "ask": 5.1, "change": 0, "volume": 10, "oi": 5, "iv": 0.25, "itm": True, "last_trade": None},
                {"contract": "C120", "strike": 120.0, "last": 0.01, "bid": 0, "ask": 0.05, "change": 0, "volume": 0, "oi": 0, "iv": 0.00001, "itm": False, "last_trade": None}]
        return Sourced({"calls": legs, "puts": []}, eod_meta("Yahoo (yfinance)"))

    async def quote(symbol):
        return Sourced({"last": 101.0}, market_meta("Finnhub", utcnow(), symbol))

    async def rf(years):
        return 0.045, "test"
    monkeypatch.setattr(P.yahoo, "option_expirations", exps, raising=False)
    monkeypatch.setattr(P.yahoo, "option_chain", chain, raising=False)
    monkeypatch.setattr(T, "get_quote", quote)
    monkeypatch.setattr(T, "risk_free", rf)

    async def no_metric(symbol):
        raise NotFound("Finnhub", "none")
    monkeypatch.setattr(P.finnhub, "metrics", no_metric)
    r = await T.option_chain("AAA", exp)
    rows = {x["strike"]: x for x in r["rows"]}
    g = rows[100.0]["call"]["greeks"]
    assert 0.5 < g["delta"] < 1 and g["gamma"] > 0 and g["theta"] < 0
    assert rows[120.0]["call"]["greeks"] is None and "implied volatility" in rows[120.0]["call"]["greeks_na"]
    assert rows[100.0]["put"] is None
    assert r["model"]["q"] == 0.0 and "assumed 0" in r["model"]["q_source"]
