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
