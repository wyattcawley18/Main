"""Provider error translation and missing-data handling with mocked HTTP."""
import httpx
import pytest
import respx

from app.core.models import MissingKey, NotFound, RateLimited, Unsupported
from app.providers.finnhub import Finnhub
from app.providers.fmp import FMP
from app.providers.registry import P
from app.providers.sec import SEC

FH = "https://finnhub.io/api/v1"
FMPB = "https://financialmodelingprep.com/stable"


@respx.mock
async def test_finnhub_quote_parses_and_labels():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(200, json={"c": 100.5, "d": 1.5, "dp": 1.5, "h": 101, "l": 99, "o": 99.5, "pc": 99, "t": 1796000000}))
    q = await P.finnhub.quote("AAPL")
    assert q.data["last"] == 100.5 and q.meta.source == "Finnhub"
    assert q.meta.freshness in ("REAL-TIME", "DELAYED", "END-OF-DAY")
    assert q.meta.as_of is not None


@respx.mock
async def test_finnhub_unknown_symbol_is_not_found():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(200, json={"c": 0, "d": None, "dp": None, "h": 0, "l": 0, "o": 0, "pc": 0, "t": 0}))
    with pytest.raises(NotFound):
        await P.finnhub.quote("ZZZZFAKE1")


async def test_finnhub_index_is_unsupported_without_a_call():
    with pytest.raises(Unsupported):
        await P.finnhub.quote("^GSPC")


@respx.mock
async def test_401_trips_circuit_breaker():
    route = respx.get(f"{FH}/quote").mock(return_value=httpx.Response(401, json={"error": "Invalid API key"}))
    with pytest.raises(MissingKey):
        await P.finnhub.quote("AAPL")
    with pytest.raises(MissingKey):
        await P.finnhub.quote("MSFT")
    assert route.call_count == 1  # second call short-circuited


async def test_missing_key_never_calls_network():
    f = Finnhub(key="")
    with pytest.raises(MissingKey) as e:
        await f.quote("AAPL")
    assert "FINNHUB_API_KEY" in e.value.reason


@respx.mock
async def test_429_becomes_rate_limited_and_backs_off():
    respx.get(f"{FH}/quote").mock(return_value=httpx.Response(429))
    with pytest.raises(RateLimited):
        await P.finnhub.quote("AAPL")
    assert P.finnhub.bucket.wait_time() > 1


@respx.mock
async def test_fmp_quota_is_enforced_locally():
    route = respx.get(f"{FMPB}/profile").mock(return_value=httpx.Response(200, json=[{"symbol": "AAPL", "companyName": "Apple"}]))
    fmp = FMP(key="k", daily_limit=2)
    await fmp.profile("AAPL")
    await fmp.profile("AAPL")
    with pytest.raises(RateLimited):
        await fmp.profile("AAPL")
    assert route.call_count == 2


@respx.mock
async def test_fmp_limit_message_exhausts_quota():
    respx.get(f"{FMPB}/profile").mock(return_value=httpx.Response(200, json={"Error Message": "Limit Reach . Please upgrade your plan"}))
    fmp = FMP(key="k", daily_limit=100)
    with pytest.raises(RateLimited):
        await fmp.profile("AAPL")
    assert await fmp.quota.used() == 100


@respx.mock
async def test_fmp_empty_list_is_not_found():
    respx.get(f"{FMPB}/profile").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(NotFound):
        await FMP(key="k").profile("ZZZZFAKE1")


@respx.mock
async def test_fmp_premium_endpoint_is_unsupported():
    respx.get(f"{FMPB}/profile").mock(return_value=httpx.Response(402, json={}))
    with pytest.raises(Unsupported):
        await FMP(key="k").profile("AAPL")


async def test_sec_requires_contact_user_agent():
    with pytest.raises(MissingKey) as e:
        await SEC(user_agent="NoEmail").company_tickers()
    assert "SEC_USER_AGENT" in e.value.reason


@respx.mock
async def test_sec_threshold_page_is_rate_limited():
    respx.get("https://www.sec.gov/files/company_tickers_exchange.json").mock(
        return_value=httpx.Response(200, text="<html><title>SEC.gov | Request Rate Threshold Exceeded</title></html>", headers={"content-type": "text/html"}))
    with pytest.raises(RateLimited):
        await P.sec.company_tickers()


@respx.mock
async def test_timeout_is_provider_down():
    from app.core.models import ProviderDown
    respx.get(f"{FH}/quote").mock(side_effect=httpx.ConnectTimeout("t"))
    with pytest.raises(ProviderDown):
        await P.finnhub.quote("AAPL")
