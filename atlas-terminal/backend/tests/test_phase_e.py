"""Phase E — PORT ledger (lots, P&L, flows, TWR/IRR, suggestions, CSV import), ALRT engine (new alert types, history,
de-duplication, ntfy/email delivery) and BRIEF (sections, scheduling, print view). No network."""
import importlib.util
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from app.core.db import get_db
from app.core.markets import eod_meta
from app.core.models import DataUnavailable, NotFound, Sourced
from app.providers.registry import P
from app.services import alerting as A
from app.services import brief as BR
from app.services import ledger as L
from app.services import tools as T

NY = ZoneInfo("America/New_York")


def tx(i, d, typ, sym=None, qty=None, price=None, amount=None, fees=0.0, lots=None, meta=None):
    return {"id": i, "date": d, "type": typ, "symbol": sym, "qty": qty, "price": price, "amount": amount, "fees": fees, "lots": lots, "meta": meta or {}}


# ================================================================== replay
def test_fifo_sell_realized_and_terms():
    b = L.replay([tx(1, "2024-01-02", "buy", "X", 10, 100, fees=10), tx(2, "2025-06-01", "buy", "X", 10, 150),
                  tx(3, "2025-06-10", "sell", "X", 15, 200, fees=15)])
    assert b.qty("X") == 5 and b.lots["X"][0]["lot_id"] == 2
    r1, r2 = b.realized
    assert r1["lot_id"] == 1 and r1["qty"] == 10 and r1["term"] == "long"
    assert r1["gain"] == pytest.approx(10 * (199 - 101))             # net price 200 − 15/15; cost 100 + 10/10
    assert r2["lot_id"] == 2 and r2["qty"] == 5 and r2["term"] == "short"
    assert not b.tracked and b.cash == pytest.approx(-1010 - 1500 + 3000 - 15)


def test_specific_lots_and_bad_selection_falls_back_to_fifo():
    base = [tx(1, "2024-01-02", "buy", "X", 10, 100), tx(2, "2024-02-01", "buy", "X", 10, 120)]
    b = L.replay(base + [tx(3, "2024-03-01", "sell", "X", 4, 130, lots=[{"lot_id": 2, "qty": 4}])])
    assert [l["qty"] for l in b.lots["X"]] == [10, 6] and b.realized[0]["lot_id"] == 2
    b2 = L.replay(base + [tx(3, "2024-03-01", "sell", "X", 4, 130, lots=[{"lot_id": 2, "qty": 3}])])
    assert b2.errors and b2.realized[0]["lot_id"] == 1                   # quantities don't add up → FIFO, reported


def test_oversell_is_reported_not_invented():
    b = L.replay([tx(1, "2024-01-02", "buy", "X", 5, 10), tx(2, "2024-02-01", "sell", "X", 8, 12)])
    assert b.qty("X") == 0 and len(b.realized) == 1 and b.realized[0]["qty"] == 5 and "exceeds" in b.errors[0]["error"]


def test_split_reinvest_dividend_and_cash_tracking():
    b = L.replay([tx(1, "2024-01-02", "deposit", amount=10_000), tx(2, "2024-01-03", "buy", "X", 10, 400),
                  tx(3, "2024-06-10", "split", "X", 4), tx(4, "2024-07-01", "dividend", "X", amount=20),
                  tx(5, "2024-08-01", "reinvest", "X", qty=0.2, price=100, amount=20), tx(6, "2024-09-01", "withdrawal", amount=1000)])
    assert b.tracked and b.qty("X") == pytest.approx(40.2)
    assert b.lots["X"][0]["cps"] == pytest.approx(100) and b.lots["X"][0]["qty"] == 40
    assert b.cash == pytest.approx(10_000 - 4000 + 20 + 0 - 1000)
    assert [i["amount"] for i in b.income] == [20, 20]
    assert b.flows == [("2024-01-02", 10_000), ("2024-09-01", -1000)]   # only deposits/withdrawals are external flows


def test_untracked_flows_are_buys_and_sales():
    b = L.replay([tx(1, "2024-01-02", "buy", "X", 10, 100, fees=5), tx(2, "2024-05-01", "dividend", "X", amount=7), tx(3, "2024-06-01", "sell", "X", 10, 110)])
    assert b.flows == [("2024-01-02", 1005), ("2024-05-01", -7), ("2024-06-01", -1100)]


def test_holding_term_boundary():
    assert L.holding_term("2024-01-01", "2024-12-31") == "short"
    assert L.holding_term("2023-01-01", "2024-01-01") == "short"   # 365 days
    assert L.holding_term("2023-01-01", "2024-01-02") == "long"    # 366 days
    assert L.holding_term("2023-01-01", "2025-01-01", date_unknown=True) == "unknown"


def test_validate():
    with pytest.raises(L.LedgerError):
        L.validate({"type": "buy", "date": "2024-01-01", "symbol": "X", "qty": 0, "price": 10})
    with pytest.raises(L.LedgerError):
        L.validate({"type": "dividend", "date": "2024-01-01", "symbol": "X"})
    with pytest.raises(L.LedgerError):
        L.validate({"type": "buy", "date": (date.today() + timedelta(days=2)).isoformat(), "symbol": "X", "qty": 1, "price": 1})
    with pytest.raises(L.LedgerError):
        L.validate({"type": "deposit", "date": "2024-01-01", "amount": 5, "lots": [{"lot_id": 1, "qty": 1}]})
    assert L.validate({"type": "Deposit", "date": "2024-01-01", "amount": 5})["type"] == "deposit"


# ================================================================== performance math
def test_twr_removes_flow_effects():
    days = ["d1", "d2", "d3"]
    # start with 100 (flow), +10% day 2, deposit 1000 at the start of day 3, then +0%
    vals = [100.0, 110.0, 1110.0]
    s = L.twr_series(days, vals, {"d1": 100.0, "d3": 1000.0})
    assert s[-1][1] == pytest.approx(110.0)
    s2 = L.twr_series(days, [100.0, None, 120.0], {"d1": 100.0})       # missing valuation is skipped, not filled
    assert [d for d, _ in s2] == ["d1", "d3"] and s2[-1][1] == pytest.approx(120.0)


def test_xirr():
    assert L.xirr([("2024-01-01", -1000), ("2024-12-31", 1100)]) == pytest.approx(0.1003, abs=1e-3)
    r = L.xirr([("2023-01-01", -1000), ("2024-01-01", -1000), ("2025-01-01", 2420)])
    x = (-1 + math.sqrt(1 + 4 * 2.42)) / 2          # 1000x² + 1000x = 2420 (yearly compounding)
    assert r == pytest.approx(x - 1, abs=2e-3)
    assert L.xirr([("2024-01-01", -1000)]) is None


def test_raw_close_undoes_later_splits():
    sp = [{"date": "2024-06-10", "ratio": 4.0}]
    assert L.raw_close(100.0, "2024-06-07", sp) == 400.0 and L.raw_close(100.0, "2024-06-10", sp) == 100.0


# ================================================================== storage, suggestions, performance (DB)
async def test_add_tx_syncs_positions_and_migration():
    db = get_db()
    await db.execute("INSERT INTO positions(portfolio, symbol, qty, cost, opened) VALUES('Main','AAA',10,50,'2024-01-05')")
    await db.execute("INSERT INTO positions(portfolio, symbol, qty, cost, opened) VALUES('Main','BBB',5,20,NULL)")
    await L.migrate_positions()
    await L.migrate_positions()                                       # one-time
    t = await L.txs("Main")
    assert len(t) == 2 and t[1]["meta"]["date_unknown"] is True and "unknown" in t[1]["note"]
    tid = await L.add_tx("Main", {"type": "sell", "date": date.today().isoformat(), "symbol": "AAA", "qty": 4, "price": 60})
    pos = {r["symbol"]: r for r in await db.fetchall("SELECT * FROM positions WHERE portfolio='Main'")}
    assert pos["AAA"]["qty"] == 6 and pos["BBB"]["opened"] is None
    await L.delete_tx(tid)
    assert (await db.fetchone("SELECT qty FROM positions WHERE symbol='AAA'"))["qty"] == 10


async def test_suggestions_accept_and_dismiss(monkeypatch):
    await L.add_tx("Div", {"type": "buy", "date": "2024-01-02", "symbol": "KO", "qty": 100, "price": 60})
    await L.add_tx("Div", {"type": "sell", "date": "2024-08-01", "symbol": "KO", "qty": 100, "price": 65})

    async def divs(sym):
        return [{"ex_date": "2023-11-30", "pay_date": "2023-12-15", "amount": 0.46, "source": "TEST"},     # before owning
                {"ex_date": "2024-03-14", "pay_date": "2024-04-01", "amount": 0.485, "source": "TEST"},
                {"ex_date": "2024-06-14", "pay_date": None, "amount": 0.485, "source": "TEST"},
                {"ex_date": "2024-09-13", "pay_date": "2024-10-01", "amount": 0.485, "source": "TEST"}]   # after selling

    async def splits(sym):
        return []
    monkeypatch.setattr(L, "dividend_history", divs)
    monkeypatch.setattr("app.services.paper._splits", splits)
    s = (await L.suggestions("Div"))["suggestions"]
    assert {x["ex_date"] for x in s} == {"2024-03-14", "2024-06-14"} and all(x["shares"] == 100 for x in s)
    no_pay = next(x for x in s if x["ex_date"] == "2024-06-14")
    assert no_pay["note"] and no_pay["amount"] == pytest.approx(48.5)
    await L.accept_suggestion("Div", next(x for x in s if x["ex_date"] == "2024-03-14"), "cash")
    await L.dismiss("Div", no_pay["key"])
    assert (await L.suggestions("Div"))["suggestions"] == []
    b = await L.book("Div")
    assert b["income"][0]["amount"] == pytest.approx(48.5) and b["income"][0]["date"] == "2024-04-01"


async def test_reinvest_needs_a_real_close(monkeypatch):
    await L.add_tx("R", {"type": "buy", "date": "2024-01-02", "symbol": "X", "qty": 10, "price": 50})

    async def bars(symbol, adjusted, years):
        return [{"d": "2024-04-01", "o": 50, "c": 52.0}], {}
    monkeypatch.setattr("app.services.backtest.bars", bars)
    sug = {"key": "div:X:2024-03-14", "kind": "dividend", "symbol": "X", "ex_date": "2024-03-14", "pay_date": "2024-04-01", "per_share": 0.5,
           "shares": 10, "amount": 5.0, "source": "TEST"}
    await L.accept_suggestion("R", sug, "reinvest")
    t = (await L.txs("R"))[-1]
    assert t["type"] == "reinvest" and t["price"] == 52.0 and t["qty"] == pytest.approx(5 / 52, rel=1e-4)
    with pytest.raises(L.LedgerError):
        await L.accept_suggestion("R", {**sug, "key": "div:X:2024-05-01", "pay_date": "2024-05-01"}, "reinvest")


async def test_performance_twr_irr_and_benchmark(monkeypatch):
    days = []
    d = date(2024, 1, 2)
    while d <= date(2024, 12, 31):
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)

    async def bars(symbol, adjusted, years):
        k = {"SPY": 0.0005, "X": 0.001}[symbol]
        return [{"d": x, "o": 100 * (1 + k) ** i, "c": 100 * (1 + k) ** i} for i, x in enumerate(days)], {"source": "TEST"}

    async def splits(sym):
        return []
    monkeypatch.setattr("app.services.backtest.bars", bars)
    monkeypatch.setattr("app.services.paper._splits", splits)
    await L.add_tx("P", {"type": "deposit", "date": "2024-01-02", "amount": 1000})
    await L.add_tx("P", {"type": "buy", "date": "2024-01-02", "symbol": "X", "qty": 10, "price": 100})
    await L.add_tx("P", {"type": "deposit", "date": "2024-07-01", "amount": 5000})       # sits in cash
    p = await L.performance("P", "SPY")
    n = len(days) - 1
    # TWR: X only grows while held; the deposit mid-way must not inflate the return
    x_ret = (1.001 ** n) - 1
    assert p["twr_pct"] < x_ret * 100 and p["twr_pct"] > 0
    assert p["benchmark_pct"] == pytest.approx((1.0005 ** n - 1) * 100, rel=1e-6)
    assert p["irr_pct"] is not None and p["cash_tracked"] is True
    assert p["final_value"] == pytest.approx(5000 + 10 * 100 * 1.001 ** n)


async def test_performance_without_transactions():
    with pytest.raises(L.LedgerError):
        await L.performance("Empty")


# ================================================================== CSV import
SCHWAB = '''"Transactions  for account ...123 as of 12/01/2026"
"Date","Action","Symbol","Description","Quantity","Price","Fees & Comm","Amount"
"03/01/2024","Buy","AAPL","APPLE INC","10","$180.00","$0.00","-$1,800.00"
"03/15/2024 as of 03/14/2024","Qualified Dividend","AAPL","APPLE INC","","","","$2.40"
"04/01/2024","Sell","AAPL","APPLE INC","5","$170.00","$0.05","$849.95"
"04/02/2024","MoneyLink Transfer","","Tfr BANK","","","","$5,000.00"
"04/03/2024","Journaled Shares","XYZ","MYSTERY","1","","",""
'''
FIDELITY = '''Brokerage

Run Date,Action,Symbol,Description,Type,Quantity,Price ($),Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date
01/05/2024,YOU BOUGHT APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,10,185.5,,,,-1855,01/08/2024
02/15/2024,DIVIDEND RECEIVED APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,,,,,,2.4,
02/16/2024,REINVESTMENT APPLE INC (AAPL) (Cash),AAPL,APPLE INC,Cash,0.013,184.6,,,,-2.4,
'''
ROBINHOOD = '''"Activity Date","Process Date","Settle Date","Instrument","Description","Trans Code","Quantity","Price","Amount"
"5/1/2024","5/1/2024","5/3/2024","MSFT","Microsoft","Buy","2","$400.00","($800.00)"
"5/2/2024","5/2/2024","5/2/2024","","ACH Deposit","ACH","","","$1,000.00"
'''


def test_parse_presets():
    s = L.parse_csv(SCHWAB, L.PRESETS["schwab"])
    assert [r["type"] for r in s["rows"]] == ["buy", "dividend", "sell", "deposit"]
    assert s["rows"][1]["date"] == "2024-03-15" and s["rows"][1]["amount"] == 2.4
    assert s["rows"][2]["fees"] == 0.05 and s["rows"][3]["amount"] == 5000
    assert len(s["unparsed"]) == 1 and "unrecognised action" in s["unparsed"][0]["reason"]
    f = L.parse_csv(FIDELITY, L.PRESETS["fidelity"])
    assert [r["type"] for r in f["rows"]] == ["buy", "dividend", "reinvest"] and f["rows"][0]["qty"] == 10
    r = L.parse_csv(ROBINHOOD, L.PRESETS["robinhood"])
    assert [x["type"] for x in r["rows"]] == ["buy", "deposit"] and r["rows"][0]["price"] == 400 and r["rows"][0]["date"] == "2024-05-01"
    bad = L.parse_csv(SCHWAB, {"date": "When", "action": "What"})
    assert bad["error"] and "not found" in bad["error"]


async def test_import_commit_skips_duplicates():
    r1 = await L.import_csv("Imp", SCHWAB, L.PRESETS["schwab"], commit=True)
    assert r1["committed"] == 4
    prev = await L.import_csv("Imp", SCHWAB, L.PRESETS["schwab"], commit=False)
    assert all(r["duplicate"] for r in prev["rows"])
    r2 = await L.import_csv("Imp", SCHWAB, L.PRESETS["schwab"], commit=True)
    assert r2["committed"] == 0
    b = await L.book("Imp")
    assert b["cash_tracked"] and len(b["realized"]) == 1


# ================================================================== alerts
def test_ma_cross_hit():
    assert A.ma_cross_hit(98, 101, 100, "any") == "up" and A.ma_cross_hit(102, 99, 100, "any") == "down"
    assert A.ma_cross_hit(98, 101, 100, "below") is None and A.ma_cross_hit(101, 102, 100, "any") is None


@pytest.fixture
async def eng(monkeypatch):
    sent = []

    async def bc(p):
        sent.append(p)
    A.alert_engine.broadcast = bc
    A.alert_engine._refs.clear()
    A.alert_engine._last.clear()

    async def ok_quote(symbol):
        if symbol == "ZZZZFAKE1":
            raise DataUnavailable("q", [NotFound("Yahoo", "no quote").as_attempt()])
        return Sourced({"last": 10}, eod_meta("TEST"))
    monkeypatch.setattr(T, "get_quote", ok_quote)
    yield sent
    A.alert_engine.broadcast = None


async def test_create_alert_validation(eng):
    with pytest.raises(ValueError):
        await T.create_alert("ZZZZFAKE1", "high_52w", None, None)
    with pytest.raises(ValueError):
        await T.create_alert("AAA", "ma_cross", None, None, {"ma": 100})
    with pytest.raises(ValueError):
        await T.create_alert(None, "earnings_soon", None, None, {"days": 0})
    with pytest.raises(ValueError):
        await T.create_alert(None, "fred_release", None, None, {"series": "bad id!"})
    with pytest.raises(ValueError):
        await T.create_alert(None, "filing_13f", None, None, {"cik": "abc"})
    aid = await T.create_alert(None, "fred_release", None, None, {"series": "unrate"})
    rows = await T.list_alerts()
    assert rows[0]["id"] == aid and rows[0]["symbol"] == "UNRATE" and rows[0]["params"]["series"] == "UNRATE" and not rows[0]["one_shot"]


async def test_live_ma_and_52w_alerts_dedupe_per_day(eng):
    await T.create_alert("AAA", "ma_cross", None, None, {"ma": 50, "direction": "any"})
    await T.create_alert("AAA", "high_52w", None, None)
    A.alert_engine._refs["AAA"] = (date.today().isoformat(), {"prev_close": 98.0, "ma50": 100.0, "ma200": None, "high_52w": 105.0,
                                                             "low_52w": 80.0, "as_of": "2026-11-30", "source": "TEST"})
    q = {"AAA": {"data": {"last": 99.0, "change_pct": 1.0}}}
    await A.alert_engine(q)
    assert eng == []
    q["AAA"]["data"]["last"] = 106.0
    await A.alert_engine(q)
    await A.alert_engine(q)                                            # same day: no repeats
    titles = sorted(p["alert"]["label"] for p in eng)
    assert len(eng) == 2 and "crossed above its 50-day MA" in titles[0] and "new 52-week high" in titles[1]
    ev = await A.events()
    assert len(ev) == 2 and all(e["delivery"]["screen"] == "sent" for e in ev)


async def test_price_alert_still_one_shot(eng):
    await T.create_alert("AAA", "above", 105, None)
    q = {"AAA": {"data": {"last": 106.0, "change_pct": 2.0}}}
    await A.alert_engine(q)
    await A.alert_engine(q)
    assert len(eng) == 1 and not (await T.list_alerts())[0]["active"]


async def test_volume_earnings_13f_fred_checks(eng, monkeypatch):
    await T.create_alert("AAA", "volume_spike", 3, None, {"multiple": 3})
    await T.create_alert(None, "earnings_soon", 7, None, {"days": 7})
    await T.create_alert(None, "filing_13f", None, None, {"cik": 1067983})
    await T.create_alert(None, "fred_release", None, None, {"series": "UNRATE"})
    await get_db().execute("INSERT INTO positions(symbol, qty, cost) VALUES('AAA', 1, 1)")

    class FakeYahoo:
        async def quotes(self, syms):
            return {"AAA": Sourced({"last": 10, "volume": 4_000_000, "avg_volume_3m": 1_000_000, "change_pct": 1}, eod_meta("TEST"))}
    monkeypatch.setattr(P, "yahoo", FakeYahoo())
    soon = (date.today() + timedelta(days=3)).isoformat()

    async def cal(start, end):
        return Sourced([{"symbol": "AAA", "date": soon, "hour": "amc", "epsEstimate": 1.2}, {"symbol": "NOTMINE", "date": soon}], eod_meta("TEST"))
    monkeypatch.setattr(P.finnhub, "earnings_calendar", cal)
    filings = [{"form": "13F-HR", "accession": "A1", "period": "2026-06-30", "filed": "2026-08-14", "entity": "BERKSHIRE"}]

    async def fl(cik):
        return list(filings)
    monkeypatch.setattr("app.services.inst.filings", fl)
    obs = [{"date": "2026-09-01", "value": 4.2}, {"date": "2026-10-01", "value": 4.1}]

    async def fred_obs(sid, start=None):
        return Sourced(list(obs), eod_meta("FRED"))
    monkeypatch.setattr(P.fred, "observations", fred_obs)
    await A.alert_engine.check_events(force=True)
    kinds = [p["alert"]["kind"] for p in eng]
    assert sorted(kinds) == ["earnings_soon", "volume_spike"]                 # 13F and FRED only record a baseline
    filings.insert(0, {"form": "13F-HR", "accession": "A2", "period": "2026-09-30", "filed": "2026-11-14", "entity": "BERKSHIRE"})
    obs.append({"date": "2026-11-01", "value": 4.0})
    from app.core import cache
    cache.cache.clear()
    await get_db().execute("DELETE FROM cache")              # entries ≥10 min are also persisted in SQLite
    await A.alert_engine.reload()
    await A.alert_engine.check_events(force=True)
    kinds = [p["alert"]["kind"] for p in eng]
    assert kinds.count("filing_13f") == 1 and kinds.count("fred_release") == 1
    assert kinds.count("earnings_soon") == 1 and kinds.count("volume_spike") == 1    # same report / same day: once


async def test_paper_fill_and_insider_hooks(eng):
    await T.create_alert(None, "paper_fill", None, None)
    await T.create_alert(None, "insider_buy", 50_000, None, {"min_value": 50_000})
    await get_db().execute("INSERT INTO positions(symbol, qty, cost) VALUES('ACME', 1, 1)")
    fill = {"id": 7, "account_id": 1, "account": "Paper", "symbol": "AAPL", "side": "buy", "qty": 1, "price": 100, "note": None}
    await A.alert_engine.on_paper_fill(fill)
    await A.alert_engine.on_paper_fill(fill)
    rows = [{"code": "P", "derivative": 0, "ticker": "ACME", "value": 60_000, "owner": "DOE", "roles": "Director", "shares": 1000, "price": 60,
             "tx_date": "2026-11-30", "accession": "X1"},
            {"code": "P", "derivative": 0, "ticker": "ACME", "value": 10_000, "owner": "SMALL", "roles": None, "shares": 10, "price": 1000,
             "tx_date": "2026-11-30", "accession": "X2"}]
    await A.alert_engine.on_insider(rows)
    labels = [p["alert"]["label"] for p in eng]
    assert len(labels) == 2 and "Paper fill" in labels[0] and "ACME" in labels[1]


@respx.mock
async def test_ntfy_delivery(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    assert (await A.send_ntfy("t", "m")).startswith("skipped")
    monkeypatch.setenv("NTFY_TOPIC", "atlas-test-topic")
    route = respx.post("https://ntfy.sh/atlas-test-topic").mock(return_value=httpx.Response(200))
    assert await A.send_ntfy("Title é", "body") == "sent"
    req = route.calls[0].request
    assert req.content == b"body" and req.headers["Title"] == "Title ?"
    respx.post("https://ntfy.sh/atlas-test-topic").mock(return_value=httpx.Response(429))
    assert "429" in await A.send_ntfy("t", "m")


async def test_email_delivery_never_leaks_password(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            sent["tls"] = True

        def login(self, u, p):
            if p != "app-pass":
                import smtplib
                raise smtplib.SMTPAuthenticationError(535, b"bad")
            sent["login"] = u

        def send_message(self, msg):
            sent["to"] = msg["To"]
    monkeypatch.setattr(A.smtplib, "SMTP", FakeSMTP)
    for k, v in {"SMTP_HOST": "smtp.example.org", "SMTP_PORT": "587", "SMTP_USER": "me@example.org", "SMTP_PASSWORD": "app-pass",
                 "ALERT_EMAIL_TO": "me@example.org"}.items():
        monkeypatch.setenv(k, v)
    assert await A.send_email("s", "b") == "sent" and sent["tls"] and sent["to"] == "me@example.org"
    monkeypatch.setenv("SMTP_PASSWORD", "wrong-secret")
    res = await A.send_email("s", "b")
    assert "rejected" in res and "wrong-secret" not in res
    monkeypatch.delenv("SMTP_HOST")
    assert (await A.send_email("s", "b")).startswith("skipped")


async def test_delivery_respects_daily_quota(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "atlas-test-topic")
    q = A.DailyQuota("ntfy.sh", 0)
    monkeypatch.setattr(A, "NTFY_QUOTA", q)
    assert "daily quota" in await A.send_ntfy("t", "m")


# ================================================================== BRIEF
def test_brief_due():
    cfg = {"enabled": True, "time": "08:30"}
    mon_0829 = datetime(2026, 11, 30, 8, 29, tzinfo=NY)
    assert not BR.due(mon_0829, cfg, False)
    assert BR.due(mon_0829 + timedelta(minutes=1), cfg, False)
    assert not BR.due(mon_0829 + timedelta(minutes=1), cfg, True)
    assert not BR.due(datetime(2026, 12, 5, 9, 0, tzinfo=NY), cfg, False)       # Saturday
    assert not BR.due(mon_0829 + timedelta(hours=2), {**cfg, "enabled": False}, False)


@pytest.fixture
def sections(monkeypatch):
    async def ok(*a, **k):
        return {"items": [{"name": "<b>x</b>", "last": 1.5}]}

    async def boom(*a, **k):
        raise DataUnavailable("FRED calendar", [NotFound("FRED", "FRED_API_KEY not set").as_attempt()])

    async def crash(*a, **k):
        raise RuntimeError("unexpected")
    for n in ("s_global", "s_rates", "s_fx_cmdty", "s_mine", "s_earnings", "s_news", "s_insiders", "s_alerts"):
        monkeypatch.setattr(BR, n, ok)
    monkeypatch.setattr(BR, "s_eco", boom)
    monkeypatch.setattr(BR, "s_news", crash)


async def test_generate_saves_and_isolates_failures(sections):
    b = await BR.generate("manual")
    titles = {s["title"]: s for s in b["sections"]}
    assert len(b["sections"]) == 9
    assert "FRED_API_KEY" in titles["Economic releases today"]["error"]
    assert "RuntimeError" in titles["Top news for my holdings"]["error"]
    assert titles["Global markets & US futures"]["items"]
    saved = await BR.get_brief(b["day"])
    assert saved["sections"][0]["title"] == "Global markets & US futures"
    page = BR.render_html(saved, "Atlas Terminal")
    assert "&lt;b&gt;x&lt;/b&gt;" in page and "<b>x</b>" not in page and "N/A — " in page and "window.print()" in page


async def test_scheduler_runs_once_per_weekday(sections):
    now = datetime.now(NY)
    d = now.date()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    t = datetime(d.year, d.month, d.day, 9, 0, tzinfo=NY)
    assert await BR.scheduler.tick(t) is True
    assert await BR.scheduler.tick(t + timedelta(minutes=5)) is False
    with pytest.raises(ValueError):
        await BR.set_config(True, "25:99")


# ================================================================== Windows autostart (command construction only)
def test_autostart_script_quotes_paths():
    spec = importlib.util.spec_from_file_location("atlas_run", Path(__file__).resolve().parents[2] / "run.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from pathlib import PureWindowsPath
    m.ROOT = PureWindowsPath(r"C:\Users\Jo O'Neil\Downloads\atlas")
    m.VENV = m.ROOT / ".venv"
    s = m.autostart_script()
    assert r"'C:\Users\Jo O''Neil\Downloads\atlas\.venv\Scripts\pythonw.exe'" in s
    assert "--background" in s and "-AtLogOn" in s and "Register-ScheduledTask" in s


async def test_failed_write_does_not_leave_a_transaction_open():
    db = get_db()
    await db.execute("INSERT INTO alert_events(kind, title, dedupe_key) VALUES('x', 't', 'k1')")
    with pytest.raises(Exception):
        await db.execute("INSERT INTO alert_events(kind, title, dedupe_key) VALUES('x', 't', 'k1')")   # duplicate key
    await L.add_tx("AfterError", {"type": "deposit", "date": "2024-01-02", "amount": 5})             # uses BEGIN … COMMIT
    assert len(await L.txs("AfterError")) == 1


async def test_editing_a_migrated_date_makes_it_known():
    await get_db().execute("INSERT INTO positions(portfolio, symbol, qty, cost, opened) VALUES('M','AAA',1,10,NULL)")
    await L.migrate_positions()
    t = (await L.txs("M"))[0]
    await L.update_tx(t["id"], {"date": "2023-05-01"})
    t2 = (await L.txs("M"))[0]
    assert t2["date"] == "2023-05-01" and t2["meta"]["date_unknown"] is False
    assert (await L.book("M"))["lots"][0]["term"] == "long"
