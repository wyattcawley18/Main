"""Phase 2 data layer: SEC XBRL statements, derived quarters, missing lines, ratios, dividends,
insider summary, news normalisation, filing-URL safety, nested lookup errors."""
from datetime import date, timedelta

import httpx
import pytest
import respx

from app.core.cache import fetch
from app.core.models import DataUnavailable, NotFound
from app.providers.registry import P
from app.services import dividends, fin, news, ownership, peers
from app.services.fin import _derive_quarter, _sec_periods, _sec_value

SEC_TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"


def fact(s, e, v, form="10-K", filed="2026-01-01"):
    return {"s": s, "e": e, "v": v, "form": form, "filed": filed, "fp": None, "fy": None}


FACTS = {
    "NetIncomeLoss": [
        fact("2024-01-01", "2024-12-31", 100), fact("2023-01-01", "2023-12-31", 80),
        fact("2025-01-01", "2025-03-31", 30, "10-Q"), fact("2025-01-01", "2025-06-30", 70, "10-Q"),
    ],
    "Revenues": [fact("2024-01-01", "2024-12-31", 1000), fact("2023-01-01", "2023-12-31", 900)],
    "Assets": [{"s": None, "e": "2024-12-31", "v": 5000, "form": "10-K", "filed": "2025-02-01"},
               {"s": None, "e": "2024-12-31", "v": 5100, "form": "10-K/A", "filed": "2025-06-01"}],
}


def test_sec_annual_periods_and_values():
    ends = _sec_periods(FACTS, "annual")
    assert ends == ["2024-12-31", "2023-12-31"]
    v, concept, _, _ = _sec_value(FACTS, ["Revenues"], "2024-12-31", "annual", False)
    assert v == 1000 and concept == "Revenues"


def test_sec_restatement_latest_filing_wins():
    v, *_ = _sec_value(FACTS, ["Assets"], "2024-12-31", "annual", True)
    assert v == 5100


def test_sec_missing_concept_is_none_not_zero():
    v, c, *_ = _sec_value(FACTS, ["GrossProfit"], "2024-12-31", "annual", False)
    assert v is None and c is None


def test_sec_quarter_derived_from_ytd():
    v, c, *_ = _derive_quarter(FACTS, ["NetIncomeLoss"], "2025-06-30")
    assert v == 40 and "derived" in c


async def _seed_sec(monkeypatch, facts=FACTS):
    async def fake_facts(symbol):
        from app.core.markets import eod_meta
        from app.core.models import Sourced
        return Sourced({"cik": 1, "name": "Test Co", "facts": facts}, eod_meta("SEC EDGAR"))
    monkeypatch.setattr(fin, "_sec_facts", fake_facts)


async def test_statement_from_sec_marks_na_and_computes(monkeypatch):
    await _seed_sec(monkeypatch)
    st = await fin.statement("TEST", "income", "annual", 10, "sec")
    rows = {r["key"]: r for r in st["rows"]}
    assert st["source"] == "SEC EDGAR" and [c["end"] for c in st["columns"]] == ["2024-12-31", "2023-12-31"]
    assert rows["revenue"]["values"] == [1000, 900]
    assert rows["gross_profit"]["values"] == [None, None] and rows["gross_profit"]["na"]
    assert rows["ebitda"]["values"] == [None, None]                 # needs inputs -> N/A, never guessed
    assert rows["revenue"]["yoy"][0] == pytest.approx(11.111, rel=1e-3)
    assert rows["revenue"]["yoy"][1] is None


async def test_ratios_from_sec(monkeypatch):
    await _seed_sec(monkeypatch)
    st = await fin.statement("TEST", "ratios", "annual", 10, "sec")
    rows = {r["key"]: r for r in st["rows"]}
    assert rows["net_margin"]["values"][0] == pytest.approx(10.0)
    assert rows["roa"]["values"][0] == pytest.approx(100 / 5100 * 100)
    assert rows["gross_margin"]["values"][0] is None


@respx.mock
async def test_fmp_over_limit_auto_uses_sec_and_fmp_free_limit_is_5(monkeypatch):
    await _seed_sec(monkeypatch)
    route = respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[]))
    st = await fin.statement("TEST", "income", "annual", 10, "auto")
    assert st["source"] == "SEC EDGAR" and route.call_count == 0


@respx.mock
async def test_unknown_ticker_gives_clean_404_reasons():
    respx.get(SEC_TICKERS).mock(return_value=httpx.Response(200, json={"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "A", "AAA", "NYSE"]]}))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(DataUnavailable) as e:
        await fin.statement("ZZZZFAKE1", "income", "annual", 10, "auto")
    assert e.value.status == 404
    assert any("not an SEC-registered ticker" in a["reason"] for a in e.value.attempts)
    assert not any("DataUnavailable(" in a["reason"] for a in e.value.attempts)


async def test_nested_data_unavailable_keeps_reasons():
    async def inner():
        raise DataUnavailable("cik", [NotFound("SEC EDGAR", "nope").as_attempt()])
    with pytest.raises(DataUnavailable) as e:
        await fetch("nest", 60, [("SEC EDGAR", inner)], "x")
    assert e.value.attempts[0]["reason"] == "nope" and e.value.status == 404


def test_dividend_cagr():
    assert dividends.cagr(1.0, 2.0, 1) == pytest.approx(100.0)
    assert dividends.cagr(1.0, 1.0, 5) == pytest.approx(0.0)
    assert dividends.cagr(0, 1.0, 3) is None


async def test_dividends_growth_uses_complete_years_only(monkeypatch):
    from app.core.markets import eod_meta
    from app.core.models import Sourced
    y = date.today().year
    rows = [{"date": f"{y - k}-06-01", "amount": 1.0 + 0.1 * (10 - k)} for k in range(1, 11)] + [{"date": f"{y}-03-01", "amount": 0.01}]

    async def yd(symbol):
        return Sourced(rows, eod_meta("Yahoo (yfinance)"))

    async def met(symbol):
        raise NotFound("Finnhub", "no metrics")
    monkeypatch.setattr(P.yahoo, "dividends", yd, raising=False)
    monkeypatch.setattr(P.finnhub, "metrics", met)
    d = await dividends.dividends("TEST")
    assert d["annual"][0]["complete"] is False          # current year excluded from growth
    assert d["growth"]["1y"] == pytest.approx((1.9 / 1.8 - 1) * 100)
    assert "error" in d["metrics"]


def test_insider_summary_counts_only_open_market():
    today = date.today()
    rows = [
        {"name": "A", "transactionCode": "P", "change": 100, "transactionPrice": 10, "transactionDate": (today - timedelta(days=10)).isoformat()},
        {"name": "B", "transactionCode": "S", "change": -50, "transactionPrice": 20, "transactionDate": (today - timedelta(days=20)).isoformat()},
        {"name": "C", "transactionCode": "A", "change": 1000, "transactionPrice": 0, "transactionDate": (today - timedelta(days=5)).isoformat()},
        {"name": "D", "transactionCode": "S", "change": -10, "transactionPrice": 20, "transactionDate": (today - timedelta(days=300)).isoformat()},
    ]
    s3 = ownership.summarize(rows, 3)
    assert (s3["buy_value"], s3["sell_value"], s3["net_value"]) == (1000, 1000, 0)
    assert ownership.summarize(rows, 12)["sell_count"] == 2


def test_news_dedupes_and_sorts_newest_first():
    items = news._norm([
        {"headline": "Old", "datetime": 1000, "source": "X", "url": "u"},
        {"headline": "New", "datetime": 2000, "source": "X", "url": "u"},
        {"headline": "new ", "datetime": 3000, "source": "Y", "url": "u"},
        {"headline": "", "datetime": 4000},
    ])
    assert [i["headline"] for i in items] == ["New", "Old"]


async def test_filing_document_rejects_non_sec_urls():
    with pytest.raises(NotFound):
        await P.sec.document("https://evil.example.com/x.htm")


@respx.mock
async def test_cmp_returns_pending_rows_when_rate_limited(monkeypatch):
    from app.core.db import get_db
    await get_db().kv_set("peers:AAA", ["BBB"])
    from app.core.models import RateLimited

    async def slow_metric(sym):
        raise RateLimited("Finnhub", "local rate limit")
    monkeypatch.setattr(P.finnhub, "metrics", slow_metric)
    res = await peers.compare("AAA", wait=0.05)
    assert res["peer_source"] == "user" and [r["symbol"] for r in res["rows"]] == ["AAA", "BBB"]
    assert res["pending"] is True
    for t in list(peers._pending.values()):
        t.cancel()
