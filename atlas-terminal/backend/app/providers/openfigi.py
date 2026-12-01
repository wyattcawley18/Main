"""OpenFIGI: CUSIP -> ticker mapping (free). Limits (official docs, checked Dec 2026):
without a key 25 requests/min and 10 jobs/request; with a free key 250/min and 100 jobs/request.
The key is sent in the X-OPENFIGI-APIKEY header (never in the URL)."""
from __future__ import annotations

from ..config import _env
from ..core import http
from ..core.models import RateLimited
from ..core.ratelimit import TokenBucket

NAME = "OpenFIGI"
URL = "https://api.openfigi.com/v3/mapping"


def id_type(code: str) -> str:
    """CUSIPs of non-US issuers start with a letter (CINS numbers, e.g. Linde G54950103); OpenFIGI only finds them as ID_CINS."""
    return "ID_CINS" if code[:1].isalpha() else "ID_CUSIP"


class OpenFIGI:
    name = NAME

    def __init__(self, key: str | None = None):
        self.key = _env("OPENFIGI_API_KEY") if key is None else key
        self.jobs_per_request = 100 if self.key else 10
        self.bucket = TokenBucket(NAME, rate=240 if self.key else 24, per=60, capacity=10 if self.key else 5)

    async def map_cusips(self, cusips: list[str], max_wait: float = 15.0) -> dict[str, dict | None]:
        """Returns cusip -> {ticker, name, exch, security_type, figi} or None when OpenFIGI has no US listing."""
        out: dict[str, dict | None] = {}
        n = self.jobs_per_request
        for i in range(0, len(cusips), n):
            chunk = cusips[i:i + n]
            await self.bucket.acquire(max_wait=max_wait)
            headers = {"Content-Type": "application/json"}
            if self.key:
                headers["X-OPENFIGI-APIKEY"] = self.key
            try:
                r = await http.client().post(URL, json=[{"idType": id_type(c), "idValue": c} for c in chunk], headers=headers,
                                             timeout=20)
            except Exception as e:
                from ..core.models import ProviderDown
                raise ProviderDown(NAME, f"network error: {type(e).__name__}")
            if r.status_code == 429:
                self.bucket.penalize(int(r.headers.get("retry-after", "30") or 30))
                raise RateLimited(NAME, "OpenFIGI rate limit reached (429)")
            if r.status_code >= 400:
                from ..core.models import ProviderDown
                raise ProviderDown(NAME, f"HTTP {r.status_code}")
            for c, res in zip(chunk, r.json()):
                data = (res or {}).get("data") or []
                pick = next((d for d in data if d.get("exchCode") == "US"), None) or (data[0] if data else None)
                out[c] = None if not pick else {"ticker": pick.get("ticker"), "name": pick.get("name"), "exch": pick.get("exchCode"),
                                                "security_type": pick.get("securityType"), "figi": pick.get("compositeFIGI") or pick.get("figi")}
        return out
