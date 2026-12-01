"""Phase 3 data layer: Treasury CSV, FX crosses, CoinGecko key errors + fallback, FRED CSV fallback,
SPDR holdings parsing & sector join, heatmap symbol mapping, movers fallback, earnings calendar."""
import io

import httpx
import pytest
import respx

from app.core.markets import eod_meta, market_meta
from app.core.models import DataUnavailable, MissingKey, NotFound, RateLimited, Sourced, utcnow
from app.providers.coingecko import CoinGecko
from app.providers.fred import FRED
from app.providers.registry import P
from app.providers.ssga import SECTOR_FUNDS, parse_holdings
from app.services import monitors as M

TREAS = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv"
CSV_HDR = 'Date,"1 Mo","1.5 Month","2 Mo","3 Mo","4 Mo","6 Mo","1 Yr","2 Yr","3 Yr","5 Yr","7 Yr","10 Yr","20 Yr","30 Yr"\n'


def _row(d, two, ten):
    return f"{d},4.0,4.0,4.0,4.0,4.0,4.0,4.0,{two},4.0,4.0,4.0,{ten},5.0,5.0\n"


@respx.mock
async def test_treasury_curve_overlays_and_spread():
    from datetime import date
    y = date.today().year
    cur = CSV_HDR + _row(f"11/30/{y}", 4.74, 4.93) + _row(f"11/23/{y}", 4.70, 4.90) + _row(f"10/30/{y}", 4.60, 4.80)
    prev = CSV_HDR + _row(f"11/28/{y-1}", 4.10, 4.30)
    respx.get(f"{TREAS}/{y}/all").mock(return_value=httpx.Response(200, text=cur))
    respx.get(f"{TREAS}/{y-1}/all").mock(return_value=httpx.Response(200, text=prev))
    c = await M.curve()
    assert c["latest"]["date"] == f"{y}-11-30"
    assert c["overlays"]["1W"]["date"] == f"{y}-11-23" and c["overlays"]["1Y"]["date"] == f"{y-1}-11-28"
    assert c["spread_2s10s"][-1]["value"] == pytest.approx(0.19)
    assert c["latest"]["yields"]["1.5 Month"] == 4.0


@respx.mock
async def test_treasury_na_cells_are_none():
    from datetime import date
    y = date.today().year
    respx.get(f"{TREAS}/{y}/all").mock(return_value=httpx.Response(200, text=CSV_HDR + f"11/30/{y},4.0,N/A,,4,4,4,4,4,4,4,4,4,4,4\n"))
    s = await P.treasury.year(y)
    assert s.data[0]["yields"]["1.5 Month"] is None and s.data[0]["yields"]["2 Mo"] is None


@respx.mock
async def test_fx_cross_matrix_from_usd_rates():
    respx.get(url__startswith="https://api.frankfurter.dev/v1/").mock(return_value=httpx.Response(200, json={
        "base": "USD", "rates": {"2026-11-27": {"EUR": 0.90, "JPY": 150.0}, "2026-11-30": {"EUR": 0.92, "JPY": 160.0}}}))
    P.yahoo.quotes_data = {}
    fx = await M.fx()
    eur_row = next(r for r in fx["matrix"] if r["base"] == "EUR")
    jpy_i = fx["currencies"].index("JPY")
    assert eur_row["cells"][jpy_i]["rate"] == pytest.approx(160 / 0.92)
    assert eur_row["cells"][jpy_i]["chg_pct"] == pytest.approx(((160 / 0.92) / (150 / 0.90) - 1) * 100)
    assert fx["date"] == "2026-11-30" and fx["prev_date"] == "2026-11-27"


@respx.mock
async def test_coingecko_bad_key_maps_to_missing_key_and_falls_back_to_yahoo():
    respx.get("https://api.coingecko.com/api/v3/coins/markets").mock(return_value=httpx.Response(200, json={
        "status": {"error_code": 10002, "error_message": "API Key Missing"}}))
    P.coingecko = CoinGecko(key="bad")
    P.yahoo.quotes_data = {"BTC-USD": {"name": "Bitcoin USD", "last": 60000.0, "market_cap": 1.2e12, "change_pct": 1.0},
                           "ETH-USD": {"name": "Ethereum USD", "last": 1700.0, "market_cap": 2e11, "change_pct": 1.5}}
    r = await M.crypto()
    assert r["meta"]["source"] == "Yahoo (yfinance)" and r["data"][0]["id"] == "BTC-USD"
    with pytest.raises(MissingKey):
        await CoinGecko(key="bad2").markets()


@respx.mock
async def test_fred_without_key_uses_public_csv_and_skips_missing_dots():
    respx.get("https://fred.stlouisfed.org/graph/fredgraph.csv").mock(return_value=httpx.Response(
        200, text="observation_date,UNRATE\n2026-08-01,4.2\n2026-09-01,.\n2026-10-01,4.1\n", headers={"content-type": "text/csv"}))
    P.fred = FRED(key="")
    s = await M.eco_series("UNRATE", 2)
    assert [o["value"] for o in s["observations"]] == [4.2, 4.1]
    assert s["chg"] == pytest.approx(-0.1) and s["meta"]["source"] == "FRED"
    assert "FRED_API_KEY" in s["info_error"]


async def test_fred_calendar_needs_key():
    P.fred = FRED(key="")
    with pytest.raises(DataUnavailable) as e:
        await M.eco_calendar()
    assert "FRED_API_KEY" in e.value.reason


@respx.mock
async def test_fred_api_parses_observations():
    respx.get("https://api.stlouisfed.org/fred/series/observations").mock(return_value=httpx.Response(200, json={
        "observations": [{"date": "2026-09-01", "value": "."}, {"date": "2026-10-01", "value": "3.5"}]}))
    s = await FRED(key="k").observations("X")
    assert s.data == [{"date": "2026-10-01", "value": 3.5}]


def _xlsx(rows: list[tuple]) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


HDR = [("Fund Name:", "X"), ("Ticker Symbol:", "X"), ("Holdings:", "As of 27-Nov-2026"), (None,),
       ("Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency")]


def test_parse_holdings_skips_cash_and_footer():
    content = _xlsx(HDR + [("APPLE INC", "AAPL", "1", "2", 8.3, "-", 1, "USD"), ("BERKSHIRE", "BRK.B", "1", "2", 1.6, "-", 1, "USD"),
                           ("US DOLLAR", "CASH_USD", "", "", 0.1, "-", 1, "USD"), (None,), ("Before investing ...",)])
    as_of, rows = parse_holdings(content)
    assert as_of == "2026-11-27" and [r["ticker"] for r in rows] == ["AAPL", "BRK.B"]


@respx.mock
async def test_sp500_joins_sectors_and_heatmap_maps_dot_tickers():
    spy = _xlsx(HDR + [("APPLE INC", "AAPL", "", "", 8.3, "-", 1, "USD"), ("BERKSHIRE", "BRK.B", "", "", 1.6, "-", 1, "USD"),
                       ("NEWCO", "NEWC", "", "", 0.01, "-", 1, "USD")])
    xlk = _xlsx(HDR + [("APPLE INC", "AAPL", "", "", 20.0, "-", 1, "USD")])
    xlf = _xlsx(HDR + [("BERKSHIRE", "BRK.B", "", "", 12.0, "-", 1, "USD")])
    ctype = {"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    for fund in SECTOR_FUNDS:
        body = {"XLK": xlk, "XLF": xlf}.get(fund, _xlsx(HDR))
        respx.get(f"https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{fund.lower()}.xlsx").mock(
            return_value=httpx.Response(200, content=body, headers=ctype))
    respx.get("https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx").mock(
        return_value=httpx.Response(200, content=spy, headers=ctype))
    P.yahoo.quotes_data = {"AAPL": {"last": 1.0, "market_cap": 5e12, "change_pct": -1.0}, "BRK-B": {"last": 1.0, "market_cap": 1e12, "change_pct": 0.5}}
    h = await M.heatmap()
    rows = {r["symbol"]: r for r in h["rows"]}
    assert rows["AAPL"]["sector"] == "Information Technology" and rows["BRK.B"]["sector"] == "Financials"
    assert rows["BRK.B"]["quote_symbol"] == "BRK-B" and rows["BRK.B"]["market_cap"] == 1e12
    assert rows["NEWC"]["sector"] == "Unclassified" and rows["NEWC"]["market_cap"] is None
    assert "1 without a sector-fund match" in h["members_meta"]["note"]


async def test_movers_fall_back_to_fmp_when_yahoo_limited(monkeypatch):
    async def limited(kind, count=50):
        raise RateLimited("Yahoo (yfinance)", "local rate limit")

    async def fmp(kind):
        return Sourced([{"symbol": "X", "last": 1.0, "change_pct": 5.0}], market_meta("FMP", utcnow(), "X"))
    monkeypatch.setattr(P.yahoo, "screen", limited, raising=False)
    monkeypatch.setattr(P.fmp, "movers", fmp)
    r = await M.movers("yahoo")
    assert r["gainers"]["meta"]["source"] == "FMP"


@respx.mock
async def test_earnings_calendar_marks_listed_and_maps_hours(monkeypatch):
    respx.get("https://finnhub.io/api/v1/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        {"symbol": "AAPL", "date": "2026-12-02", "hour": "amc", "epsEstimate": 2.0},
        {"symbol": "OTCX", "date": "2026-12-01", "hour": "", "epsEstimate": None}]}))

    async def uni():
        return {"rows": [["AAPL", "Apple Inc.", "Nasdaq"], ["OTCX", "Otc Co", "OTC"]], "meta": None, "note": None}
    monkeypatch.setattr("app.services.symbols.universe", uni)
    c = await M.earnings_calendar("this")
    assert [r["symbol"] for r in c["rows"]] == ["OTCX", "AAPL"]
    aapl = c["rows"][1]
    assert aapl["listed"] and aapl["hour"] == "After close" and aapl["name"] == "Apple Inc."
    assert not c["rows"][0]["listed"] and c["rows"][0]["hour"] is None
