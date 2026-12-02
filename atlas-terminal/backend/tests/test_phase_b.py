"""Phase B — INST (13F) and INSD (Form 4): parsing, units, amendments, quarter-over-quarter changes,
CUSIP→ticker mapping via OpenFIGI (incl. rate limits and missing mappings), insider feed filters,
cluster buys, alerts and missing/stale-data handling. No network: HTTP is mocked with respx."""
import asyncio
from datetime import date, timedelta

import httpx
import pytest
import respx

from app.core.db import get_db
from app.core.models import DataUnavailable, RateLimited
from app.providers.openfigi import URL as FIGI_URL
from app.providers.openfigi import OpenFIGI
from app.providers.registry import P
from app.services import inst as I
from app.services import insd as D

TODAY = date.today()


def d(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


# ------------------------------------------------------------------ 13F parsing
INFO = b"""<?xml version="1.0"?>
<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
 <infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
  <value>1000</value><shrsOrPrnAmt><sshPrnamt>10</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
  <investmentDiscretion>SOLE</investmentDiscretion></infoTable>
 <infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
  <value>500</value><shrsOrPrnAmt><sshPrnamt>5</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
  <investmentDiscretion>DFND</investmentDiscretion></infoTable>
 <infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
  <value>200</value><shrsOrPrnAmt><sshPrnamt>2</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
  <putCall>Put</putCall><investmentDiscretion>SOLE</investmentDiscretion></infoTable>
 <infoTable><nameOfIssuer>OBSCURE CO</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>999999999</cusip>
  <value>300</value><shrsOrPrnAmt><sshPrnamt>30</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
  <investmentDiscretion>SOLE</investmentDiscretion></infoTable>
</informationTable>"""

PRIMARY = b"""<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler"><formData><coverPage>
<reportCalendarOrQuarter>09-30-2026</reportCalendarOrQuarter><isAmendment>{amend}</isAmendment>{atype}
<filingManager><name>TEST CAPITAL</name></filingManager></coverPage></formData></edgarSubmission>"""


def primary(amend=False, atype=None) -> bytes:
    return PRIMARY.replace(b"{amend}", b"true" if amend else b"false").replace(
        b"{atype}", f"<amendmentType>{atype}</amendmentType>".encode() if atype else b"")


def test_parse_info_table_fields():
    rows = I.parse_info_table(INFO)
    assert len(rows) == 4
    assert rows[0] == {"issuer": "APPLE INC", "cls": "COM", "cusip": "037833100", "value": 1000.0, "shares": 10.0,
                       "share_type": "SH", "put_call": None, "discretion": "SOLE"}
    assert rows[2]["put_call"] == "PUT"


def test_parse_primary_period_and_amendment():
    p = I.parse_primary(primary(True, "RESTATEMENT"))
    assert p["period"] == "2026-09-30" and p["is_amendment"] and p["amendment_type"] == "RESTATEMENT"
    assert I.parse_primary(primary())["is_amendment"] is False


def test_aggregate_merges_lines_and_keeps_puts_separate():
    agg = {(r["cusip"], r["put_call"]): r for r in I.aggregate(I.parse_info_table(INFO), in_thousands=False)}
    common = agg[("037833100", None)]
    assert common["value"] == 1500 and common["shares"] == 15 and common["lines"] == 2 and common["discretion"] == "DFND/SOLE"
    assert agg[("037833100", "PUT")]["shares"] == 2


def test_aggregate_thousands_before_2023():
    agg = I.aggregate(I.parse_info_table(INFO), in_thousands=True)
    assert next(r for r in agg if r["put_call"] is None and r["cusip"] == "037833100")["value"] == 1_500_000


def R(cusip, shares, value=None, pc=None, issuer="X"):
    return {"cusip": cusip, "put_call": pc, "issuer": issuer, "cls": "COM", "share_type": "SH",
            "value": float(value if value is not None else shares * 10), "shares": float(shares), "lines": 1, "discretion": "SOLE"}


def test_changes_classification():
    prev = [R("A", 100), R("B", 100), R("C", 100), R("D", 100)]
    cur = [R("A", 150), R("B", 50), R("C", 100), R("E", 10)]
    out = {r["cusip"]: r for r in I.changes(cur, prev)}
    assert out["A"]["change"] == "ADDED" and out["A"]["share_change"] == 50 and out["A"]["share_change_pct"] == 50
    assert out["B"]["change"] == "REDUCED" and out["B"]["share_change_pct"] == -50
    assert out["C"]["change"] == "UNCHANGED"
    assert out["E"]["change"] == "NEW" and out["E"]["prev_shares"] == 0 and out["E"]["share_change_pct"] is None
    assert out["D"]["change"] == "SOLD OUT" and out["D"]["shares"] == 0 and out["D"]["prev_shares"] == 100


def test_changes_without_previous_quarter_is_not_invented():
    out = I.changes([R("A", 1)], None)
    assert out[0]["change"] is None and out[0]["share_change"] is None and out[0]["prev_shares"] is None


def test_norm_name():
    assert I.norm_name("Apple Inc.") == I.norm_name("APPLE INC") == "APPLE"
    assert I.norm_name("Bank of America Corp /DE/") == "BANK OF AMERICA"


# ------------------------------------------------------------------ 13F loading over (mocked) EDGAR
CIK = 1234
SUBS = {"name": "TEST CAPITAL LLC", "filings": {"recent": {
    "accessionNumber": ["0000001234-26-000003", "0000001234-26-000002", "0000001234-26-000001", "0000001234-22-000001"],
    "form": ["13F-HR/A", "13F-HR", "13F-HR", "13F-HR"],
    "filingDate": ["2026-11-20", "2026-11-14", "2026-08-14", "2022-11-14"],
    "reportDate": ["2026-09-30", "2026-09-30", "2026-06-30", "2022-09-30"],
    "primaryDocument": ["primary_doc.xml"] * 4}, "files": []}}

Q2 = b"""<informationTable><infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
<value>2000</value><shrsOrPrnAmt><sshPrnamt>20</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt><investmentDiscretion>SOLE</investmentDiscretion></infoTable>
<infoTable><nameOfIssuer>GONE CORP</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>111111111</cusip>
<value>100</value><shrsOrPrnAmt><sshPrnamt>1</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt><investmentDiscretion>SOLE</investmentDiscretion></infoTable>
</informationTable>"""
AMEND = b"""<informationTable><infoTable><nameOfIssuer>LATE ADD INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>222222222</cusip>
<value>700</value><shrsOrPrnAmt><sshPrnamt>7</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt><investmentDiscretion>SOLE</investmentDiscretion></infoTable>
</informationTable>"""


class FakeFIGI:
    """Deterministic OpenFIGI stand-in."""
    jobs_per_request = 10

    def __init__(self, table=None, fail=None):
        self.table = table or {}
        self.fail = fail
        self.key = None
        self.calls = []
        self.bucket = type("B", (), {"rate": 24})()

    async def map_cusips(self, cusips, max_wait=15.0):
        self.calls.append(list(cusips))
        if self.fail:
            raise self.fail
        return {c: ({"ticker": self.table[c], "name": None, "exch": "US", "security_type": "Common Stock", "figi": "BBG" + c}
                    if c in self.table else None) for c in cusips}


def mock_edgar(amend_type="NEW HOLDINGS"):
    base = f"https://www.sec.gov/Archives/edgar/data/{CIK}"
    respx.get(f"https://data.sec.gov/submissions/CIK{CIK:010d}.json").mock(return_value=httpx.Response(200, json=SUBS))
    for acc, info, prim in (("000000123426000002", INFO, primary()), ("000000123426000001", Q2, primary()),
                            ("000000123426000003", AMEND, primary(True, amend_type))):
        respx.get(f"{base}/{acc}/index.json").mock(return_value=httpx.Response(200, json={"directory": {"item": [
            {"name": "primary_doc.xml"}, {"name": "infotable.xml"}, {"name": f"{acc}-index.htm"}]}}))
        respx.get(f"{base}/{acc}/infotable.xml").mock(return_value=httpx.Response(200, content=info))
        respx.get(f"{base}/{acc}/primary_doc.xml").mock(return_value=httpx.Response(200, content=prim))


@pytest.fixture
def figi():
    f = FakeFIGI({"037833100": "AAPL", "222222222": "LATE"})
    P.openfigi = f
    I._queue.clear()
    I._mapper_task = None
    yield f
    if I._mapper_task:
        I._mapper_task.cancel()
    I._mapper_task = None
    I._queue.clear()


@respx.mock
async def test_fund_view_end_to_end(figi):
    mock_edgar()
    v = await I.fund(CIK)
    assert v["period"] == "2026-09-30" and v["prev_period"] == "2026-06-30"
    assert v["filed"] == "2026-11-14" and v["lag_days"] == 45
    assert v["units"] == "dollars"
    assert [f["type"] for f in v["filings_applied"]] == ["ORIGINAL", "NEW HOLDINGS"]
    rows = {(r["cusip"], r["put_call"]): r for r in v["rows"]}
    aapl = rows[("037833100", None)]
    assert aapl["ticker"] == "AAPL" and aapl["change"] == "REDUCED" and aapl["shares"] == 15 and aapl["prev_shares"] == 20
    assert rows[("222222222", None)]["change"] == "NEW"          # added by the NEW HOLDINGS amendment
    assert rows[("111111111", None)]["change"] == "SOLD OUT" and rows[("111111111", None)]["pct"] is None
    obscure = rows[("999999999", None)]
    assert obscure["ticker"] is None and obscure["ticker_status"] == "no US listing in OpenFIGI"
    # percent of portfolio is computed over current (non-sold) positions and sums to 100
    assert v["total_value"] == 1500 + 200 + 300 + 700
    assert sum(r["pct"] for r in v["rows"] if r["pct"] is not None) == pytest.approx(100)
    assert v["counts"]["SOLD OUT"] == 1 and v["counts"]["NEW"] == 3  # put line, obscure and late add are new vs Q2
    assert v["meta"]["source"].startswith("SEC EDGAR")


@respx.mock
async def test_restatement_amendment_replaces_holdings(figi):
    mock_edgar("RESTATEMENT")
    v = await I.fund(CIK)
    cur = [r for r in v["rows"] if r["change"] != "SOLD OUT"]
    assert [r["cusip"] for r in cur] == ["222222222"] and v["filings_applied"][-1]["type"] == "RESTATEMENT"


@respx.mock
async def test_fund_old_period_uses_thousands(figi):
    mock_edgar()
    old = "000000123422000001"
    base = f"https://www.sec.gov/Archives/edgar/data/{CIK}/{old}"
    respx.get(f"{base}/index.json").mock(return_value=httpx.Response(200, json={"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "t.xml"}]}}))
    respx.get(f"{base}/t.xml").mock(return_value=httpx.Response(200, content=Q2))
    respx.get(f"{base}/primary_doc.xml").mock(return_value=httpx.Response(200, content=primary()))
    v = await I.fund(CIK, "2022-09-30")
    assert v["units"].startswith("thousands")
    assert next(r for r in v["rows"] if r["cusip"] == "037833100")["value"] == 2_000_000
    assert v["prev_period"] is None and all(r["change"] is None for r in v["rows"])


@respx.mock
async def test_fund_missing_filer_is_unavailable(figi):
    respx.get(f"https://data.sec.gov/submissions/CIK{999:010d}.json").mock(return_value=httpx.Response(404))
    with pytest.raises(DataUnavailable):
        await I.fund(999)


@respx.mock
async def test_previous_quarter_failure_is_reported_not_invented(figi):
    mock_edgar()
    respx.get(f"https://www.sec.gov/Archives/edgar/data/{CIK}/000000123426000001/index.json").mock(return_value=httpx.Response(500))
    v = await I.fund(CIK)
    assert v["prev_error"] and all(r["change"] is None for r in v["rows"])


@respx.mock
async def test_mapping_rate_limited_leaves_rows_pending(figi):
    figi.fail = RateLimited("OpenFIGI", "OpenFIGI rate limit reached (429)")
    mock_edgar()
    v = await I.fund(CIK)
    assert all(r["ticker"] is None and r["ticker_status"] == "mapping pending" for r in v["rows"])
    assert v["mapping"]["queued"] == 4  # unique CUSIPs (the put shares AAPL's CUSIP)
    # while the background mapper is busy (it backs off after the 429), the screen does not wait on OpenFIGI again
    for _ in range(5):
        await asyncio.sleep(0)
    assert not I._mapper_task.done() and I.mapping_status()["error"]
    n = len(figi.calls)
    await I.fund(CIK)
    assert len(figi.calls) == n


@respx.mock
async def test_mapping_is_cached(figi):
    mock_edgar()
    await I.fund(CIK)
    n = len(figi.calls)
    from app.core import cache
    cache.cache.clear()
    await I.fund(CIK)
    assert len(figi.calls) == n  # every CUSIP (found or not) was cached in SQLite


def test_enqueue_puts_new_requests_first(figi, monkeypatch):
    monkeypatch.setattr(I, "_mapper_task", type("T", (), {"done": lambda self: False})())
    I.enqueue(["AAAAAAAA1", "AAAAAAAA2"])
    I.enqueue(["BBBBBBBB1", "AAAAAAAA2", "bad"])
    assert list(I._queue) == ["BBBBBBBB1", "AAAAAAAA2", "AAAAAAAA1"]


# ------------------------------------------------------------------ OpenFIGI provider
@respx.mock
async def test_openfigi_prefers_us_listing_and_sends_key_in_header():
    route = respx.post(FIGI_URL).mock(return_value=httpx.Response(200, json=[
        {"data": [{"ticker": "AAPL LN", "exchCode": "LN"}, {"ticker": "AAPL", "exchCode": "US", "securityType": "Common Stock", "compositeFIGI": "BBG000B9XRY4"}]},
        {"warning": "No identifier found."}]))
    f = OpenFIGI(key="secret-key")
    res = await f.map_cusips(["037833100", "000000000"])
    assert res["037833100"]["ticker"] == "AAPL" and res["037833100"]["figi"] == "BBG000B9XRY4"
    assert res["000000000"] is None
    req = route.calls[0].request
    assert req.headers["X-OPENFIGI-APIKEY"] == "secret-key" and "secret-key" not in str(req.url)
    assert f.jobs_per_request == 100


@respx.mock
async def test_openfigi_without_key_batches_by_10():
    route = respx.post(FIGI_URL).mock(side_effect=lambda req: httpx.Response(200, json=[{"data": []}] * len(__import__("json").loads(req.content))))
    f = OpenFIGI(key="")
    res = await f.map_cusips([f"00000000{i}" for i in range(10)] + ["0000000AA", "0000000AB"], max_wait=30)
    assert len(route.calls) == 2 and len(res) == 12
    assert "X-OPENFIGI-APIKEY" not in route.calls[0].request.headers


@respx.mock
async def test_openfigi_429_backs_off():
    respx.post(FIGI_URL).mock(return_value=httpx.Response(429, headers={"retry-after": "60"}))
    f = OpenFIGI(key="")
    with pytest.raises(RateLimited):
        await f.map_cusips(["037833100"])
    assert f.bucket.wait_time() > 30
    with pytest.raises(RateLimited):  # local bucket refuses instead of hammering the API
        await f.map_cusips(["037833100"], max_wait=1)


# ------------------------------------------------------------------ reverse lookup (AAPL INST)
@respx.mock
async def test_holders_of_matches_by_cusip_and_by_name(figi, monkeypatch):
    mock_edgar()

    async def uni():
        return {"rows": [["AAPL", "Apple Inc.", "NASDAQ"], ["GONE", "Gone Corp", "NYSE"]]}
    monkeypatch.setattr("app.services.symbols.universe", uni)
    await I.set_tracked([{"cik": CIK, "name": "Test"}])
    h = await I.holders_of("AAPL")      # nothing mapped yet: falls back to the normalised issuer name
    assert {r["match"] for r in h["rows"]} == {"issuer name"} and len(h["rows"]) == 2  # common + put
    await I._store_map({"037833100": {"ticker": "AAPL"}})
    h = await I.holders_of("AAPL")
    assert {r["match"] for r in h["rows"]} == {"CUSIP→ticker"} and len(h["rows"]) == 2
    g = await I.holders_of("GONE")
    assert g["rows"][0]["match"] == "issuer name" and g["rows"][0]["change"] == "SOLD OUT"
    assert (await I.holders_of("ZZZZFAKE1"))["rows"] == []


async def test_tracked_defaults_and_dedupes():
    assert len(await I.tracked()) == len(I.SHORTLIST)
    await I.set_tracked([{"cik": "5", "name": "A"}, {"cik": 5, "name": "dup"}, {"cik": 6}])
    assert await I.tracked() == [{"cik": 5, "name": "A"}, {"cik": 6, "name": "6"}]


# ------------------------------------------------------------------ Form 4
def form4(ticker="ACME", code="P", shares="1000", price="12.50", owner="DOE JANE", director=True, tx_date=None, deriv=False):
    tx = f"""<transactionDate><value>{tx_date or d(2)}</value></transactionDate>
      <transactionCoding><transactionFormType>4</transactionFormType><transactionCode>{code}</transactionCode></transactionCoding>
      <transactionAmounts><transactionShares><value>{shares}</value></transactionShares>
        <transactionPricePerShare>{f'<value>{price}</value>' if price else '<footnoteId id="F1"/>'}</transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>{'A' if code in 'PAM' else 'D'}</value></transactionAcquiredDisposedCode></transactionAmounts>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>5000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
      <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>"""
    table = (f"<derivativeTable><derivativeTransaction><securityTitle><value>Stock Option</value></securityTitle>{tx}</derivativeTransaction></derivativeTable>"
             if deriv else
             f"<nonDerivativeTable><nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle>{tx}</nonDerivativeTransaction></nonDerivativeTable>")
    return f"""<SEC-DOCUMENT>header junk
<XML>
<?xml version="1.0"?>
<ownershipDocument>
 <schemaVersion>X0508</schemaVersion><documentType>4</documentType>
 <issuer><issuerCik>0000111111</issuerCik><issuerName>Acme Corp</issuerName><issuerTradingSymbol>{ticker.lower()}</issuerTradingSymbol></issuer>
 <reportingOwner><reportingOwnerId><rptOwnerCik>0000222222</rptOwnerCik><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>
  <reportingOwnerRelationship><isDirector>{'1' if director else '0'}</isDirector><isOfficer>true</isOfficer><officerTitle>CFO</officerTitle></reportingOwnerRelationship></reportingOwner>
 {table}
</ownershipDocument>
</XML></SEC-DOCUMENT>"""


def test_parse_form4_purchase():
    rows = D.parse_form4(form4(), "0000222222-26-000001", d(1))
    assert len(rows) == 1
    r = rows[0]
    assert r["ticker"] == "ACME" and r["issuer"] == "Acme Corp" and r["issuer_cik"] == 111111
    assert r["owner"] == "DOE JANE" and r["roles"] == "Director, Officer" and r["title"] == "CFO"
    assert r["code"] == "P" and r["acq_disp"] == "A" and r["shares"] == 1000 and r["price"] == 12.5 and r["value"] == 12500
    assert r["owned_after"] == 5000 and r["ownership"] == "D" and r["derivative"] == 0


def test_parse_form4_missing_price_is_na_not_zero():
    r = D.parse_form4(form4(code="A", price=None), "x", None)[0]
    assert r["price"] is None and r["value"] is None


def test_parse_form4_derivative_and_garbage():
    assert D.parse_form4(form4(deriv=True), "x", None)[0]["derivative"] == 1
    assert D.parse_form4("<html>not a form 4</html>", "x", None) == []


ATOM = """<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Latest Filings</title>
<entry><title>4 - DOE JANE (0000222222) (Reporting)</title>
 <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/222222/000022222226000001/0000222222-26-000001-index.htm"/>
 <updated>2026-12-01T16:05:01-05:00</updated></entry>
<entry><title>4 - Acme Corp (0000111111) (Issuer)</title>
 <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/111111/000022222226000001/0000222222-26-000001-index.htm"/>
 <updated>2026-12-01T16:05:01-05:00</updated></entry>
</feed>"""


def test_parse_feed_dedupes_owner_and_issuer_entries():
    items = D.parse_feed(ATOM)
    assert items == [{"accession": "0000222222-26-000001", "path": "edgar/data/222222/000022222226000001/0000222222-26-000001.txt", "filed": "2026-12-01"}]


def test_parse_daily_index_only_form4():
    idx = """Form Type   Company Name   CIK   Date Filed  File Name
---------------------------------------------------------------------
4           ACME CORP      111111     20261130    edgar/data/111111/0000222222-26-000009.txt
4/A         ACME CORP      111111     20261130    edgar/data/111111/0000222222-26-000010.txt
424B2       BANK           333333     20261130    edgar/data/333333/0000333333-26-000001.txt
"""
    items = D.parse_daily_index(idx)
    assert [i["accession"] for i in items] == ["0000222222-26-000009", "0000222222-26-000010"]
    assert items[0]["filed"] == "2026-11-30"


@pytest.fixture
def col():
    c = D.Collector()
    c.bucket.rate = 1000
    c.bucket.capacity = 1000
    c.bucket.tokens = 1000
    return c


def mock_doc(acc_tail: int, **kw):
    path = f"edgar/data/1/{acc_tail:018d}/0000222222-26-{acc_tail:06d}.txt"
    respx.get(f"https://www.sec.gov/Archives/{path}").mock(return_value=httpx.Response(200, text=form4(**kw)))
    return {"accession": f"0000222222-26-{acc_tail:06d}", "path": path, "filed": d(1)}


@respx.mock
async def test_ingest_feed_and_filters(col):
    items = [mock_doc(1, owner="A ONE", shares="1000", price="100"),            # $100k buy
             mock_doc(2, owner="B TWO", shares="10", price="10"),               # $100 buy
             mock_doc(3, owner="C THREE", code="S", shares="500", price="50"),  # sale
             mock_doc(4, owner="D FOUR", ticker="OTHR", deriv=True, code="M"),
             mock_doc(5, owner="E FIVE", ticker="OLD", tx_date=d(60))]
    assert await col.ingest(items, live=False) == 5
    assert await col.ingest(items, live=False) == 0  # already known: not re-downloaded
    f = await D.feed("P", days=30)
    assert {r["owner"] for r in f["rows"]} == {"A ONE", "B TWO"}
    assert f["rows"][0]["code_desc"] == "Open-market purchase"
    assert {r["owner"] for r in (await D.feed("P", min_value=50_000))["rows"]} == {"A ONE"}
    assert {r["owner"] for r in (await D.feed(None, days=30))["rows"]} == {"A ONE", "B TWO", "C THREE"}
    assert {r["owner"] for r in (await D.feed(None, days=30, include_derivative=True))["rows"]} == {"A ONE", "B TWO", "C THREE", "D FOUR"}
    assert {r["owner"] for r in (await D.feed("P", days=90))["rows"]} == {"A ONE", "B TWO", "E FIVE"}
    assert (await D.feed(None, ticker="OTHR", include_derivative=True))["rows"][0]["owner"] == "D FOUR"
    cov = (await D.coverage())["coverage"]
    assert cov["filings"] == 5 and cov["transactions"] == 5 and cov["errors"] == 0


@respx.mock
async def test_cluster_buys_need_three_distinct_insiders(col):
    await col.ingest([mock_doc(i, owner=f"INSIDER {i % 3}") for i in range(1, 5)], live=False)
    await col.ingest([mock_doc(10, ticker="TWO", owner="X"), mock_doc(11, ticker="TWO", owner="Y")], live=False)
    f = await D.feed("P")
    assert [c["ticker"] for c in f["clusters"]] == ["ACME"] and f["clusters"][0]["insiders"] == 3
    only = await D.feed("P", clusters_only=True)
    assert {r["ticker"] for r in only["rows"]} == {"ACME"}


@respx.mock
async def test_scope_filters_to_holdings_and_watchlists(col):
    await col.ingest([mock_doc(1, ticker="ACME"), mock_doc(2, ticker="WLX"), mock_doc(3, ticker="NOPE")], live=False)
    db = get_db()
    note = await D.feed("P", scope="holdings")
    assert note["rows"] == [] and "No symbols" in note["note"]
    await db.execute("INSERT INTO positions(symbol, qty, cost) VALUES('ACME', 1, 1)")
    await db.execute("INSERT INTO watchlists(id, name) VALUES(99, 'T')")
    await db.execute("INSERT INTO watchlist_items(wl_id, symbol) VALUES(99, 'WLX')")
    assert {r["ticker"] for r in (await D.feed("P", scope="holdings"))["rows"]} == {"ACME"}
    assert {r["ticker"] for r in (await D.feed("P", scope="watchlists"))["rows"]} == {"WLX"}
    assert {r["ticker"] for r in (await D.feed("P", scope="mine"))["rows"]} == {"ACME", "WLX"}


@respx.mock
async def test_failed_download_is_recorded_not_faked(col):
    respx.get("https://www.sec.gov/Archives/edgar/data/1/bad.txt").mock(return_value=httpx.Response(503))
    await col.ingest([{"accession": "bad", "path": "edgar/data/1/bad.txt", "filed": d(1)}], live=False)
    cov = (await D.coverage())["coverage"]
    assert cov["errors"] == 1 and cov["transactions"] == 0


@respx.mock
async def test_live_poll_feed_down_keeps_state_and_reports(col):
    respx.get(url__startswith="https://www.sec.gov/cgi-bin/browse-edgar").mock(return_value=httpx.Response(503))
    await col.poll_live()
    assert col.state["last_error"] and col.state["last_poll"] is None


@respx.mock
async def test_insider_buy_alert_only_for_holdings_above_threshold(col):
    from app.services.alerting import alert_engine
    sent = []

    async def bc(m):
        sent.append(m)
    alert_engine.broadcast = bc
    await alert_engine.reload()
    await get_db().execute("INSERT INTO positions(symbol, qty, cost) VALUES('ACME', 1, 1)")
    await col.ingest([mock_doc(1, shares="10000", price="20")], live=True)
    assert sent == []  # alerts are off by default
    await D.set_alert_config(True, 100_000)
    await col.ingest([mock_doc(2, shares="10000", price="20", owner="BIG BUYER")], live=True)   # $200k ACME
    await col.ingest([mock_doc(3, shares="10", price="20", owner="SMALL")], live=True)            # $200
    await col.ingest([mock_doc(4, ticker="NOTMINE", shares="10000", price="20")], live=True)
    await col.ingest([mock_doc(5, shares="10000", price="20", owner="BACKFILL")], live=False)    # backfill never alerts
    assert len(sent) == 1 and "BIG BUYER" in sent[0]["alert"]["message"] and "ACME" in sent[0]["alert"]["label"]
    assert (await D.alert_config())["enabled"] is True
    with pytest.raises(ValueError):
        await D.set_alert_config(True, -1)


@respx.mock
async def test_backfill_marks_missing_index_and_today(col, monkeypatch):
    respx.get(url__startswith="https://www.sec.gov/Archives/edgar/daily-index/").mock(return_value=httpx.Response(404))
    await col.backfill(days=3)
    vals = list(col.state["backfill"].values())
    assert any("no index" in v for v in vals)
    assert len(vals) == 3


@respx.mock
async def test_13f_nt_notice_explains_missing_recent_quarters(figi):
    mock_edgar()
    subs = {**SUBS, "filings": {"recent": {k: list(v) for k, v in SUBS["filings"]["recent"].items()}, "files": []}}
    rec = subs["filings"]["recent"]
    for k, v in (("accessionNumber", "0000001234-27-000001"), ("form", "13F-NT"), ("filingDate", "2027-02-14"),
                 ("reportDate", "2026-12-31"), ("primaryDocument", "primary_doc.xml")):
        rec[k].insert(0, v)
    respx.get(f"https://data.sec.gov/submissions/CIK{CIK:010d}.json").mock(return_value=httpx.Response(200, json=subs))
    v = await I.fund(CIK)
    assert v["period"] == "2026-09-30" and "13F-NT" in v["notice"] and "2026-12-31" in v["notice"]
    assert "2026-12-31" not in v["periods"]


@respx.mock
async def test_openfigi_uses_cins_for_non_us_issuers():
    route = respx.post(FIGI_URL).mock(return_value=httpx.Response(200, json=[{"data": [{"ticker": "LIN", "exchCode": "US"}]},
                                                                            {"data": [{"ticker": "AAPL", "exchCode": "US"}]}]))
    await OpenFIGI(key="").map_cusips(["G54950103", "037833100"])
    import json
    sent = json.loads(route.calls[0].request.content)
    assert [j["idType"] for j in sent] == ["ID_CINS", "ID_CUSIP"]


async def test_negative_mappings_are_rechecked_and_cins_migration(figi):
    db = get_db()
    old = 1_000_000.0
    await db.execute("INSERT INTO cusip_map(cusip, found, mapped_at) VALUES('G54950103', 0, ?)", (__import__("time").time(),))
    await db.execute("INSERT INTO cusip_map(cusip, found, mapped_at) VALUES('999999999', 0, ?)", (old,))
    await db.execute("INSERT INTO cusip_map(cusip, ticker, found, mapped_at) VALUES('037833100', 'AAPL', 1, ?)", (old,))
    m = await I.cached_map(["G54950103", "999999999", "037833100"])
    assert set(m) == {"G54950103", "037833100"}          # month-old "not found" is treated as unknown again
    await I.migrate_cins()
    assert set(await I.cached_map(["G54950103", "037833100"])) == {"037833100"}
    await I.migrate_cins()                                 # idempotent
