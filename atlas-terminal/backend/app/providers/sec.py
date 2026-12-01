"""SEC EDGAR (no key). Fair-access policy: <=10 req/s and a descriptive User-Agent with contact email."""
from __future__ import annotations

from ..config import settings
from ..core import http
from ..core.markets import eod_meta
from ..core.models import MissingKey, NotFound, Sourced
from ..core.ratelimit import TokenBucket

NAME = "SEC EDGAR"
WWW = "https://www.sec.gov"
DATA = "https://data.sec.gov"


class SEC:
    name = NAME

    def __init__(self, user_agent: str | None = None):
        self.user_agent = settings.sec_user_agent if user_agent is None else user_agent
        self.bucket = TokenBucket(NAME, rate=8, per=1, capacity=8)

    def _headers(self) -> dict:
        if not self.user_agent or "@" not in self.user_agent:
            raise MissingKey(NAME, 'SEC_USER_AGENT not set in .env (format: "Your Name you@email.com")')
        return {"User-Agent": self.user_agent}

    async def _get(self, url: str, **params):
        r = await http.get(NAME, url, params=params or None, headers=self._headers(), bucket=self.bucket)
        if "text/html" in r.headers.get("content-type", "") and "Rate Threshold" in r.text[:2000]:
            from ..core.models import RateLimited
            raise RateLimited(NAME, "SEC request-rate threshold page returned")
        return r

    async def company_tickers(self) -> Sourced:
        r = await self._get(f"{WWW}/files/company_tickers_exchange.json")
        j = r.json()
        fields = j.get("fields") or []
        rows = [dict(zip(fields, row)) for row in j.get("data") or []]
        if not rows:
            raise NotFound(NAME, "empty ticker list")
        return Sourced(rows, eod_meta(NAME, note="SEC company_tickers_exchange.json"))

    async def submissions(self, cik: int) -> Sourced:
        r = await self._get(f"{DATA}/submissions/CIK{int(cik):010d}.json")
        return Sourced(r.json(), eod_meta(NAME))

    # ------------------------------------------------------------------ filings & XBRL
    async def companyfacts(self, cik: int) -> Sourced:
        r = await self._get(f"{DATA}/api/xbrl/companyfacts/CIK{int(cik):010d}.json")
        j = r.json()
        if not (j.get("facts") or {}).get("us-gaap"):
            raise NotFound(NAME, "no us-gaap XBRL financial data (funds/ETFs and foreign filers usually have none)")
        return Sourced(j, eod_meta(NAME, note="XBRL company facts (as reported in 10-K/10-Q)"))

    async def filings(self, cik: int) -> Sourced:
        s = await self.submissions(cik)
        rec = ((s.data.get("filings") or {}).get("recent")) or {}
        keys = ["accessionNumber", "filingDate", "reportDate", "form", "primaryDocument", "primaryDocDescription", "size", "items"]
        cols = {k: rec.get(k) or [] for k in keys}
        n = len(cols["accessionNumber"])
        rows = []
        for i in range(n):
            acc = cols["accessionNumber"][i]
            doc = cols["primaryDocument"][i] if i < len(cols["primaryDocument"]) else ""
            base = f"{WWW}/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
            rows.append({
                "accession": acc,
                "filed": cols["filingDate"][i] if i < len(cols["filingDate"]) else None,
                "period": (cols["reportDate"][i] if i < len(cols["reportDate"]) else None) or None,
                "form": cols["form"][i] if i < len(cols["form"]) else None,
                "description": (cols["primaryDocDescription"][i] if i < len(cols["primaryDocDescription"]) else None) or None,
                "items": (cols["items"][i] if i < len(cols["items"]) else None) or None,
                "size": cols["size"][i] if i < len(cols["size"]) else None,
                "url": f"{base}/{doc}" if doc else f"{base}/",
                "index_url": f"{base}/{acc}-index.htm",
            })
        latest = rows[0]["filed"] if rows else None
        return Sourced({"name": s.data.get("name"), "cik": int(cik), "filings": rows},
                       eod_meta(NAME, as_of=latest, note="EDGAR submissions (most recent ~1,000 filings)"))

    async def document(self, url: str) -> tuple[bytes, str]:
        """Fetch a filing document (only www.sec.gov/Archives paths are allowed)."""
        if not url.startswith(f"{WWW}/Archives/edgar/data/"):
            raise NotFound(NAME, "only SEC EDGAR archive documents can be opened")
        r = await self._get(url)
        return r.content, r.headers.get("content-type", "text/html")
