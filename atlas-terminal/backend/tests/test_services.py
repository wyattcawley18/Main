"""Service-level behaviour: fallback across providers, batch budgets, N/A with reasons, API errors."""
import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.core.models import DataUnavailable, ProviderDown
from app.providers.registry import P
from app.services import company, quotes
from .conftest import FakeYahoo

FH = "https://finnhub.io/api/v1"


@respx.mock
async def test_quote_falls_back_to_yahoo_when_finnhub_rejects_key():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(401, json={}))
    P.yahoo = FakeYahoo({"AAPL": {"last": 10.0, "change": 1.0, "change_pct": 11.1}})
    q = await quotes.get_quote("AAPL")
    assert q.meta.source == "Yahoo (yfinance)" and q.data["last"] == 10.0


@respx.mock
async def test_fake_ticker_fails_gracefully_with_reasons():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(200, json={"c": 0, "pc": 0, "t": 0}))
    with pytest.raises(DataUnavailable) as e:
        await quotes.get_quote("ZZZZFAKE1")
    assert e.value.status == 404
    assert {a["provider"] for a in e.value.attempts} == {"Finnhub", "Yahoo (yfinance)"}


@respx.mock
async def test_batch_spends_finnhub_budget_then_uses_one_yahoo_call():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(200, json={"c": 5, "d": 0, "dp": 0, "h": 5, "l": 5, "o": 5, "pc": 5, "t": 1796000000}))
    syms = ["A", "B", "C", "D", "^GSPC"]
    P.yahoo = FakeYahoo({s: {"last": 1.0, "change": 0, "change_pct": 0} for s in syms})
    out = await quotes.batch_quotes(syms, finnhub_budget=2)
    assert out["A"]["meta"]["source"] == "Finnhub" and out["B"]["meta"]["source"] == "Finnhub"
    assert out["C"]["meta"]["source"].startswith("Yahoo") and out["^GSPC"]["meta"]["source"].startswith("Yahoo")
    assert len([c for c in P.yahoo.calls if c[0] == "quotes"]) == 1


@respx.mock
async def test_batch_reports_error_per_symbol_when_everything_fails():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(401, json={}))
    P.yahoo = FakeYahoo(fail=ProviderDown("Yahoo (yfinance)", "timeout"))
    out = await quotes.batch_quotes(["AAPL"])
    assert "error" in out["AAPL"] and "timeout" in out["AAPL"]["error"]["reason"]


@respx.mock
async def test_des_marks_missing_fields_na_with_reason():
    respx.get(f"{FH}/stock/profile2").mock(return_value=httpx.Response(200, json={"name": "Tiny Co", "country": "US", "shareOutstanding": 10.0}))
    respx.get(f"{FH}/stock/metric").mock(return_value=httpx.Response(200, json={"metric": {"peTTM": 12.5}}))
    respx.get(f"{FH}/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": []}))
    respx.get(url__startswith="https://financialmodelingprep.com").mock(return_value=httpx.Response(200, json=[]))
    d = await company.des("TINY")
    f = d["fields"]
    assert f["name"]["v"] == "Tiny Co" and f["name"]["src"] == "Finnhub"
    assert f["pe"]["v"] == 12.5
    assert f["shares_out"]["v"] == 10_000_000
    assert f["description"]["v"] is None and "FMP" in f["description"]["na"]
    assert f["next_earnings"]["v"] is None and f["next_earnings"]["na"]


def test_api_returns_404_json_for_fake_ticker(monkeypatch, tmp_path):
    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "db_path", tmp_path / "api.sqlite3")

    async def boom(sym):
        raise DataUnavailable(f"quote {sym}", [{"provider": "Finnhub", "kind": "not_found", "reason": "no quote"}])

    monkeypatch.setattr(quotes, "get_quote", boom)
    with TestClient(app) as c:
        r = c.get("/api/quote/ZZZZFAKE1")
        assert r.status_code == 404
        assert r.json()["error"]["attempts"][0]["provider"] == "Finnhub"
        assert c.get("/api/quote/bad$sym").status_code == 400
