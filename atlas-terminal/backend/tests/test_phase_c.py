"""Phase C — EARN (report history, session-correct reactions, implied move), ETF (issuer file / N-PORT, overlap,
look-through) and MACRO (FRED tiles). No network: providers are faked or mocked with respx."""
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
import respx

from app.core.markets import eod_meta, market_meta
from app.core.models import DataUnavailable, NotFound, RateLimited, Sourced, utcnow
from app.providers.fred import FRED
from app.providers.registry import P
from app.services import earn as E
from app.services import etf as X
from app.services import inst as I
from app.services import macro as M

from .conftest import FakeYahoo

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)


# ================================================================== EARN: pure helpers
def test_timing_of():
    assert E.timing_of("2026-11-17T16:00:00-05:00") == "AMC"
    assert E.timing_of("2026-10-13T06:00:00-04:00") == "BMO"
    assert E.timing_of("2026-10-13T12:30:00-04:00") == "DMH"
    assert E.timing_of("2026-10-13T00:00:00-04:00") is None      # Yahoo's "time not announced"
    assert E.timing_of("2026-10-13") is None
    assert E.timing_of("2026-11-17T21:05:00+00:00") == "AMC"     # converted to New York time
    assert E.finnhub_timing("amc") == "AMC" and E.finnhub_timing("") is None


CLOSES = {"2026-11-12": 100.0, "2026-11-13": 102.0, "2026-11-16": 110.0, "2026-11-17": 99.0}   # Fri 13th, Mon 16th


def test_reaction_bmo_uses_previous_close_to_report_day_close():
    r = E.reaction(CLOSES, "2026-11-16", "BMO")
    assert (r["before_date"], r["after_date"]) == ("2026-11-13", "2026-11-16")
    assert r["move_pct"] == pytest.approx((110 / 102 - 1) * 100)


def test_reaction_amc_uses_report_close_to_next_session_over_weekend():
    r = E.reaction(CLOSES, "2026-11-13", "AMC")
    assert (r["before_date"], r["after_date"]) == ("2026-11-13", "2026-11-16")
    assert r["move_pct"] == pytest.approx((110 / 102 - 1) * 100)


def test_reaction_missing_data_is_na_not_guessed():
    assert E.reaction(CLOSES, "2026-11-17", "AMC")["move_pct"] is None          # next session not traded yet
    assert E.reaction(CLOSES, "2026-11-16", None)["move_pct"] is None           # unknown time
    assert "unknown" in E.reaction(CLOSES, "2026-11-16", None)["why"]
    assert E.reaction(CLOSES, "2020-01-01", "BMO")["move_pct"] is None          # before history
    assert E.reaction(CLOSES, "2026-11-14", "BMO")["move_pct"] is None          # Saturday: no report-day close


def test_move_stats():
    s = E.move_stats([5.0, -3.0, 1.0, -10.0])
    assert s["avg_abs"] == pytest.approx(4.75) and s["median_abs"] == pytest.approx(4.0) and (s["up"], s["down"]) == (2, 2)
    assert E.move_stats([])["avg_abs"] is None


def test_pick_expiry_covers_the_reaction_day():
    exps = ["2026-11-13", "2026-11-16", "2026-11-20"]
    assert E.pick_expiry(exps, date(2026, 11, 13), "AMC") == "2026-11-16"   # Friday after close -> Monday
    assert E.pick_expiry(exps, date(2026, 11, 13), "BMO") == "2026-11-13"   # same-day expiry captures the move
    assert E.pick_expiry(exps, date(2026, 11, 21), "BMO") is None


def opt(strike, bid, ask, last_trade=NOW - timedelta(hours=1), contract="C"):
    return {"strike": strike, "bid": bid, "ask": ask, "last": None, "last_trade": last_trade.isoformat() if last_trade else None, "contract": contract}


def test_implied_move_atm_straddle():
    calls = [opt(95, 7, 7.2), opt(100, 4.0, 4.2), opt(105, 2, 2.2)]
    puts = [opt(95, 1.9, 2.1), opt(100, 3.8, 4.0), opt(105, 6, 6.4)]
    r = E.implied_move(calls, puts, 101.0, NOW)
    assert r["strike"] == 100 and r["call_mid"] == pytest.approx(4.1) and r["put_mid"] == pytest.approx(3.9)
    assert r["pct"] == pytest.approx((4.1 + 3.9) / 101 * 100)


def test_implied_move_na_cases():
    assert "no two-sided quote" in E.implied_move([opt(100, 0, 4.2)], [opt(100, 3.8, 4)], 100, NOW)["why"]
    assert "no two-sided quote" in E.implied_move([opt(100, None, None)], [opt(100, 3.8, 4)], 100, NOW)["why"]
    assert "crossed" in E.implied_move([opt(100, 5, 4)], [opt(100, 3.8, 4)], 100, NOW)["why"]
    old = NOW - timedelta(days=10)
    assert "stale" in E.implied_move([opt(100, 4, 4.2, old)], [opt(100, 3.8, 4, old)], 100, NOW)["why"]
    assert E.implied_move([opt(100, 4, 4.2)], [opt(105, 3.8, 4)], 100, NOW)["pct"] is None   # no common strike


# ================================================================== EARN: assembled view
class EarnYahoo(FakeYahoo):
    def __init__(self, dates=None, chain=None, exps=None, **kw):
        super().__init__(**kw)
        self.dates = dates
        self.chain = chain
        self.exps = exps or []

    async def earnings_dates(self, symbol, limit=16):
        if not self.dates:
            raise NotFound(self.name, f"no earnings dates for {symbol}")
        return Sourced(self.dates, eod_meta(self.name))

    async def option_expirations(self, symbol):
        if not self.exps:
            raise NotFound(self.name, "no listed options")
        return Sourced(self.exps, eod_meta(self.name))

    async def option_chain(self, symbol, exp):
        return Sourced(self.chain, market_meta(self.name, NOW, symbol, declared_delay_min=15))


def future(days):
    return (date.today() + timedelta(days=days)).isoformat()


def past(days):
    return (date.today() - timedelta(days=days)).isoformat()


@pytest.fixture
def earn_env(monkeypatch):
    closes = {}
    d = date.today() - timedelta(days=200)
    v = 100.0
    while d <= date.today():
        if d.weekday() < 5:
            v *= 1.01
            closes[d.isoformat()] = round(v, 4)
        d += timedelta(days=1)

    async def dc(symbol, span="5Y"):
        return closes

    async def gq(symbol):
        return Sourced({"last": 100.0}, market_meta("TEST", utcnow(), symbol))
    monkeypatch.setattr(E, "daily_closes", dc)
    monkeypatch.setattr(E, "get_quote", gq)
    monkeypatch.setattr(E, "utcnow", lambda: datetime.now(timezone.utc))
    return closes


def last_weekday(days_ago):
    d = date.today() - timedelta(days=days_ago)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


@respx.mock
async def test_earnings_merges_sources_and_measures_moves(earn_env):
    r1, r2 = last_weekday(40), last_weekday(130)
    nxt = future(30)
    while date.fromisoformat(nxt).weekday() >= 4:
        nxt = (date.fromisoformat(nxt) + timedelta(days=1)).isoformat()
    after = (date.fromisoformat(nxt) + timedelta(days=1)).isoformat()
    lt = datetime.now(timezone.utc).isoformat()
    P.yahoo = EarnYahoo(dates=[
        {"when": f"{nxt}T16:00:00-05:00", "eps_est": 1.5, "eps_actual": None, "surprise_pct": None},
        {"when": f"{r1}T16:00:00-05:00", "eps_est": 1.0, "eps_actual": 1.1, "surprise_pct": 10.0},
        {"when": f"{r2}T06:00:00-05:00", "eps_est": 0.8, "eps_actual": 0.7, "surprise_pct": None},
    ], exps=[after], chain={"calls": [{**opt(100, 4, 4.2), "last_trade": lt}], "puts": [{**opt(100, 3.8, 4.0), "last_trade": lt}]})
    respx.get(url__startswith="https://finnhub.io/api/v1/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        {"date": nxt, "hour": "amc", "epsEstimate": 1.52, "revenueEstimate": 5e9, "epsActual": None, "revenueActual": None}]}))
    respx.get(url__startswith="https://finnhub.io/api/v1/stock/earnings").mock(return_value=httpx.Response(200, json=[]))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[
        {"date": r1, "epsActual": 1.1, "epsEstimated": 1.0, "revenueActual": 4.2e9, "revenueEstimated": 4e9}]))
    v = await E.earnings("TEST")
    assert v["next"]["date"] == nxt and v["next"]["timing"] == "AMC"
    assert v["next"]["eps_est"] == 1.5 and v["next"]["rev_est"] == 5e9                # Yahoo EPS, Finnhub revenue
    by = {r["date"]: r for r in v["reports"]}
    assert by[r1]["rev_actual"] == 4.2e9 and by[r1]["rev_surprise_pct"] == pytest.approx(5.0)
    assert by[r2]["surprise_computed"] and by[r2]["surprise_pct"] == pytest.approx(-12.5)
    assert by[r1]["after_date"] > r1 and by[r2]["after_date"] == r2                   # AMC vs BMO sessions
    assert v["stats"]["n"] == 2
    im = v["implied"]
    assert im["pct"] == pytest.approx(8.0) and im["expiry"] == after and im["warning"] is None


@respx.mock
async def test_earnings_conflicting_next_dates_and_unknown_time(earn_env):
    a, b = future(20), future(50)
    P.yahoo = EarnYahoo(dates=[{"when": f"{b}T00:00:00-05:00", "eps_est": 0.2, "eps_actual": None, "surprise_pct": None},
                               {"when": f"{last_weekday(60)}T16:00:00-05:00", "eps_est": 0.1, "eps_actual": 0.2, "surprise_pct": 100.0}])
    respx.get(url__startswith="https://finnhub.io/api/v1/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        {"date": a, "hour": "", "epsEstimate": 0.21}]}))
    respx.get(url__startswith="https://finnhub.io/api/v1/stock/earnings").mock(return_value=httpx.Response(200, json=[]))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(402, json={}))
    v = await E.earnings("SMALL")
    assert v["next"]["date"] == a and a in v["next_conflict"] and b in v["next_conflict"]
    assert v["implied"]["pct"] is None and "time unknown" in v["implied"]["why"]


@respx.mock
async def test_earnings_far_expiry_is_flagged(earn_env):
    nxt = future(10)
    while date.fromisoformat(nxt).weekday() >= 5:
        nxt = (date.fromisoformat(nxt) + timedelta(days=1)).isoformat()
    lt = datetime.now(timezone.utc).isoformat()
    P.yahoo = EarnYahoo(dates=[{"when": f"{nxt}T06:00:00-05:00", "eps_est": 1, "eps_actual": None, "surprise_pct": None}],
                        exps=[future(60)], chain={"calls": [{**opt(100, 4, 4.2), "last_trade": lt}], "puts": [{**opt(100, 3.8, 4), "last_trade": lt}]})
    respx.get(url__startswith="https://finnhub.io").mock(return_value=httpx.Response(200, json={}))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[]))
    v = await E.earnings("FAR")
    assert v["implied"]["pct"] is not None and "upper bound" in v["implied"]["warning"]


@respx.mock
async def test_earnings_for_fund_or_fake_ticker_is_unavailable(earn_env):
    P.yahoo = EarnYahoo(dates=None)
    respx.get(url__startswith="https://finnhub.io").mock(return_value=httpx.Response(200, json={}))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[
        {"date": "2017-11-29", "epsActual": None, "epsEstimated": None}]))     # number-less leftovers are dropped
    with pytest.raises(DataUnavailable):
        await E.earnings("SPY")


@respx.mock
async def test_earnings_yahoo_rate_limited_falls_back_to_other_sources(earn_env):
    class Limited(EarnYahoo):
        async def earnings_dates(self, symbol, limit=16):
            raise RateLimited(self.name, "Yahoo rate limited the request")
    P.yahoo = Limited()
    r = last_weekday(30)
    respx.get(url__startswith="https://finnhub.io/api/v1/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        {"date": r, "hour": "bmo", "epsEstimate": 1.0, "epsActual": 1.2, "revenueEstimate": 1e9, "revenueActual": 1.1e9}]}))
    respx.get(url__startswith="https://finnhub.io/api/v1/stock/earnings").mock(return_value=httpx.Response(200, json=[]))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[]))
    v = await E.earnings("RL")
    assert v["reports"][0]["timing"] == "BMO" and v["reports"][0]["move_pct"] is not None
    assert "Yahoo" in v["errors"]


# ================================================================== ETF: pure helpers
NPORT = b"""<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData>
<genInfo><seriesName>Test Growth ETF</seriesName><seriesId>S000000001</seriesId><repPdEnd>2026-09-30</repPdEnd><repPdDate>2026-09-30</repPdDate></genInfo>
<fundInfo><netAssets>1000000.00</netAssets></fundInfo>
<invstOrSecs>
 <invstOrSec><name>Apple Inc.</name><title>Apple Inc.</title><cusip>037833100</cusip><identifiers><isin value="US0378331005"/></identifiers>
  <balance>100</balance><units>NS</units><valUSD>600000</valUSD><pctVal>60.0</pctVal><assetCat>EC</assetCat><invCountry>US</invCountry></invstOrSec>
 <invstOrSec><name>Foreign Co</name><title>Foreign Co</title><cusip>G25839104</cusip><identifiers><isin value="GB00BDCPN049"/></identifiers>
  <balance>50</balance><units>NS</units><valUSD>300000</valUSD><pctVal>30.0</pctVal><assetCat>EC</assetCat><invCountry>GB</invCountry></invstOrSec>
 <invstOrSec><name>N/A</name><title>Index Future</title><cusip>N/A</cusip><identifiers><ticker value="NQZ6_"/></identifiers>
  <balance>2</balance><units>NC</units><valUSD>5000</valUSD><pctVal>0.5</pctVal><assetCat>DE</assetCat><invCountry>US</invCountry></invstOrSec>
 <invstOrSec><name>Cash fund</name><title>Money market</title><cusip>000000000</cusip>
  <balance>95000</balance><units>NS</units><valUSD>95000</valUSD><pctVal>9.5</pctVal><assetConditional assetCat="STIV"/><invCountry>US</invCountry></invstOrSec>
</invstOrSecs></formData></edgarSubmission>"""


def test_parse_nport():
    d = X.parse_nport(NPORT)
    assert d["series_name"] == "Test Growth ETF" and d["period_end"] == "2026-09-30" and d["net_assets"] == 1e6
    rows = d["rows"]
    assert [r["cusip"] for r in rows] == ["037833100", "G25839104", None, None]
    assert rows[0]["weight"] == 60.0 and rows[0]["value_usd"] == 600000 and rows[0]["country"] == "US"
    assert rows[2]["name"] == "Index Future" and rows[2]["file_ticker"] == "NQZ6_" and rows[2]["asset_cat"] == "DE"
    assert rows[3]["asset_cat"] == "STIV"


def test_breakdown_groups_and_drops_rounding_noise():
    b = X.breakdown([{"weight": 60, "s": "A"}, {"weight": 30, "s": "B"}, {"weight": 10, "s": None}, {"weight": -0.001, "s": "C"}], "s", "Other")
    assert b == [{"name": "A", "weight": 60}, {"name": "B", "weight": 30}, {"name": "Other", "weight": 10}]


def test_overlap_math():
    a = [{"cusip": "C1", "ticker": "AAA", "weight": 50}, {"cusip": "C2", "ticker": "BBB", "weight": 30}, {"cusip": "C3", "ticker": "CCC", "weight": 20}]
    b = [{"cusip": "C1", "ticker": "AAA", "weight": 10}, {"cusip": None, "ticker": "BBB", "weight": 40}, {"cusip": "C9", "ticker": "ZZZ", "weight": 50}]
    o = X.overlap(a, b)
    assert o["n_common"] == 2 and o["overlap_pct"] == pytest.approx(10 + 30)   # BBB matched by ticker fallback
    assert o["a_in_b_pct"] == pytest.approx(80) and o["b_in_a_pct"] == pytest.approx(50)
    assert X.overlap(a, [])["overlap_pct"] == 0


def test_look_through_math():
    fund = {"rows": [{"ticker": "AAPL", "cusip": "037833100", "weight": 10, "asset_cat": "EC", "sector": "IT", "name": "Apple"},
                     {"ticker": "MSFT", "cusip": "594918104", "weight": 5, "asset_cat": "EC", "sector": "IT", "name": "Microsoft"},
                     {"ticker": None, "cusip": "XXXXXXXX1", "weight": 3, "asset_cat": "EC", "sector": None, "name": "Unmapped"},
                     {"ticker": None, "cusip": None, "weight": 2, "asset_cat": "STIV", "sector": None, "name": "Cash"}],
            "as_of": "2026-11-30"}
    lt = X.look_through([{"symbol": "AAPL", "market_value": 1000, "sector": "IT"}, {"symbol": "SPY", "market_value": 10000, "sector": None}],
                        {"SPY": fund})
    by = {r["ticker"] or r["name"]: r for r in lt["rows"]}
    assert lt["total"] == 11000
    assert by["AAPL"]["direct"] == 1000 and by["AAPL"]["via_funds"] == pytest.approx(1000) and by["AAPL"]["total"] == pytest.approx(2000)
    assert by["AAPL"]["pct"] == pytest.approx(2000 / 11000 * 100)
    assert by["Unmapped"]["via_funds"] == pytest.approx(300)
    # 100% - (10+5+3) = 82% of SPY is not attributed to single stocks here (cash + the rest of the fund)
    assert lt["residual"] == [{"fund": "SPY", "value": pytest.approx(8200)}]
    assert sum(s["value"] for s in lt["sectors"]) == pytest.approx(11000)


# ================================================================== ETF: source routing
class FakeSSGA:
    def __init__(self, files=None):
        self.files = files or {}
        self.calls = []

    async def fund_file(self, fund):
        self.calls.append(fund)
        if fund not in self.files:
            raise NotFound("State Street SPDR holdings", f"State Street publishes no holdings file for {fund}")
        return Sourced({"fund_name": f"SPDR {fund}", "as_of": "2026-11-30", "holdings": self.files[fund]}, eod_meta("State Street SPDR holdings", "2026-11-30"))

    async def sp500(self):
        return Sourced([{"ticker": "AAPL", "name": "Apple", "weight": 7, "sector": "Information Technology"}], eod_meta("State Street SPDR holdings"))


class FakeFIGI:
    jobs_per_request = 10
    key = None

    def __init__(self, table):
        self.table = table
        self.bucket = type("B", (), {"rate": 24})()

    async def map_cusips(self, cusips, max_wait=15.0):
        return {c: ({"ticker": self.table[c]} if c in self.table else None) for c in cusips}


MF = {"fields": ["cik", "seriesId", "classId", "symbol"], "data": [[1064641, "S000006415", "C000017601", "XLK"],
                                                                 [999, "S000000001", "C000000001", "TGE"]]}
ATOM = """<feed><entry><content><accession-number>0000000999-26-000010</accession-number><filing-date>2026-11-28</filing-date>
<filing-href>https://www.sec.gov/Archives/edgar/data/999/000000099926000010/0000000999-26-000010-index.htm</filing-href>
<filing-type>NPORT-P</filing-type></content></entry></feed>"""


@pytest.fixture
def etf_env(monkeypatch):
    P.ssga = FakeSSGA({"SPY": [{"ticker": "AAPL", "name": "APPLE INC", "weight": 7.0, "cusip": "037833100", "shares": 1.0},
                               {"ticker": "ZZZ", "name": "Z CORP", "weight": 3.0, "cusip": None, "shares": 1.0}]})
    P.openfigi = FakeFIGI({"037833100": "AAPL"})
    I._queue.clear()
    I._mapper_task = None

    async def no_sector(t):
        return None
    monkeypatch.setattr("app.services.tools._sector", no_sector)
    X._sector_memo.clear()
    X._series_index = None
    respx.get("https://www.sec.gov/files/company_tickers_mf.json").mock(return_value=httpx.Response(200, json=MF))
    yield
    if I._mapper_task:
        I._mapper_task.cancel()
    I._mapper_task = None
    I._queue.clear()


@respx.mock
async def test_spdr_uit_uses_issuer_file(etf_env):
    v = await X.holdings("SPY")
    assert v["source_kind"] == "issuer file" and v["n_holdings"] == 2 and v["as_of"] == "2026-11-30"
    assert v["rows"][0]["sector"] == "Information Technology" and v["rows"][1]["sector"] is None
    assert v["countries"] is None and "no country column" in v["countries_na"]


@respx.mock
async def test_nport_fund_with_mapping_and_lag(etf_env):
    respx.get(url__startswith="https://www.sec.gov/cgi-bin/browse-edgar").mock(return_value=httpx.Response(200, text=ATOM))
    respx.get("https://www.sec.gov/Archives/edgar/data/999/000000099926000010/primary_doc.xml").mock(return_value=httpx.Response(200, content=NPORT))
    v = await X.holdings("TGE")
    assert v["source_kind"] == "N-PORT" and v["as_of"] == "2026-09-30" and v["filed"] == "2026-11-28" and v["lag_days"] == 59
    rows = {r["name"]: r for r in v["rows"]}
    assert rows["Apple Inc."]["ticker"] == "AAPL" and rows["Apple Inc."]["sector"] == "Information Technology"
    assert rows["Foreign Co"]["ticker"] is None and rows["Foreign Co"]["ticker_status"] == "no US listing in OpenFIGI"
    assert rows["Index Future"]["sector"] == "Non-equity"
    assert {c["name"]: c["weight"] for c in v["countries"]} == {"US": 70.0, "GB": 30.0}
    assert "N-PORT" in v["meta"]["note"] and "59 days" in v["meta"]["note"]


@respx.mock
async def test_spdr_trust_falls_back_to_nport_when_issuer_file_missing(etf_env):
    respx.get(url__startswith="https://www.sec.gov/cgi-bin/browse-edgar").mock(return_value=httpx.Response(200, text=ATOM))
    respx.get("https://www.sec.gov/Archives/edgar/data/999/000000099926000010/primary_doc.xml").mock(return_value=httpx.Response(200, content=NPORT))
    v = await X.holdings("XLK")            # SPDR trust, but our fake has no XLK file
    assert v["source_kind"] == "N-PORT" and P.ssga.calls == ["XLK"]


@respx.mock
async def test_not_a_fund_is_na_without_network_calls(etf_env):
    with pytest.raises(DataUnavailable) as e:
        await X.holdings("AAPL")
    assert "not an ETF" in e.value.reason and P.ssga.calls == []


@respx.mock
async def test_overlap_endpoint_warns_on_different_dates(etf_env):
    respx.get(url__startswith="https://www.sec.gov/cgi-bin/browse-edgar").mock(return_value=httpx.Response(200, text=ATOM))
    respx.get("https://www.sec.gov/Archives/edgar/data/999/000000099926000010/primary_doc.xml").mock(return_value=httpx.Response(200, content=NPORT))
    o = await X.compare("SPY", "TGE")
    assert o["n_common"] == 1 and o["overlap_pct"] == pytest.approx(7.0) and "different days" in o["warning"]


@respx.mock
async def test_nport_series_without_filings(etf_env):
    respx.get(url__startswith="https://www.sec.gov/cgi-bin/browse-edgar").mock(return_value=httpx.Response(200, text="<feed></feed>"))
    with pytest.raises(DataUnavailable) as e:
        await X.holdings("TGE")
    assert "no public N-PORT" in e.value.reason


# ================================================================== MACRO
def test_spark_thins_without_inventing_points():
    obs = [{"date": (date(2024, 1, 1) + timedelta(days=i)).isoformat(), "value": float(i)} for i in range(800)]
    s = M.spark(obs, years=2, points=50)
    pts = s["points"]
    assert len(pts) <= 51 and pts[-1] == [obs[-1]["date"], obs[-1]["value"]]
    real = {(o["date"], o["value"]) for o in obs}
    assert all((d, v) in real for d, v in pts)                     # every point is an actual observation
    assert s["of"] == len([o for o in obs if o["date"] >= (date.fromisoformat(obs[-1]["date"]) - timedelta(days=730)).isoformat()])
    assert M.spark([])["points"] == []


def csv_series(rows):
    return "observation_date,X\n" + "\n".join(f"{d},{v}" for d, v in rows)


@respx.mock
async def test_tile_without_fred_key_uses_csv_and_explains_release_na():
    P.fred = FRED(key="")
    today = date.today()
    rows = [((today - timedelta(days=30 * i)).isoformat(), 100 + i) for i in range(30, -1, -1)]
    respx.get(url__startswith="https://fred.stlouisfed.org/graph/fredgraph.csv").mock(return_value=httpx.Response(
        200, text=csv_series(rows), headers={"content-type": "text/csv"}))
    t = await M.tile("CPIAUCSL", "CPI", "yoy")
    assert t["last"]["value"] == 100 and t["yoy_mode"] == "pct" and t["yoy_pct"] is not None
    assert t["next_release"]["date"] is None and "FRED_API_KEY" in t["next_release"]["why"]
    r = await M.tile("DGS10", "10Y", "level")
    assert r["yoy_mode"] == "diff" and r["yoy_pct"] is None and r["yoy_diff"] == pytest.approx(100 - 112)


@respx.mock
async def test_tile_next_release_with_key():
    P.fred = FRED(key="test-fred")
    today = date.today()
    obs = [{"date": (today - timedelta(days=30 * i)).isoformat(), "value": str(4 + i / 100)} for i in range(14, -1, -1)]
    respx.get("https://api.stlouisfed.org/fred/series/observations").mock(return_value=httpx.Response(200, json={"observations": obs}))
    respx.get("https://api.stlouisfed.org/fred/series").mock(return_value=httpx.Response(200, json={"seriess": [{"id": "UNRATE", "units_short": "%"}]}))
    respx.get("https://api.stlouisfed.org/fred/series/release").mock(return_value=httpx.Response(200, json={"releases": [{"id": 50, "name": "Employment Situation"}]}))
    sched = respx.get("https://api.stlouisfed.org/fred/release/dates").mock(return_value=httpx.Response(200, json={"release_dates": [
        {"release_id": 50, "date": (today - timedelta(days=3)).isoformat()}, {"release_id": 50, "date": (today + timedelta(days=4)).isoformat()}]}))
    t = await M.tile("UNRATE", "Unemployment", "level")
    assert t["next_release"]["date"] == (today + timedelta(days=4)).isoformat() and t["next_release"]["release"] == "Employment Situation"
    assert "api_key" in str(sched.calls[0].request.url)  # key goes to FRED's own API only; never logged (httpx logging is silenced)
    assert t["units"] == "%"


@respx.mock
async def test_tile_missing_series_reports_error():
    P.fred = FRED(key="")
    respx.get(url__startswith="https://fred.stlouisfed.org/graph/fredgraph.csv").mock(return_value=httpx.Response(404))
    t = await M.tile("NOPE", "Nope", "level")
    assert t["error"]["reason"] and "last" not in t


@respx.mock
async def test_fred_rate_limit_is_reported_per_tile():
    P.fred = FRED(key="")
    respx.get(url__startswith="https://fred.stlouisfed.org/graph/fredgraph.csv").mock(return_value=httpx.Response(429))
    t = await M.tile("UNRATE", "Unemployment", "level")
    assert "error" in t
