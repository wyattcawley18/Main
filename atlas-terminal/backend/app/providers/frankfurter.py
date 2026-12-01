"""Frankfurter (ECB and other central-bank reference rates). Daily, no key."""
from __future__ import annotations

from datetime import date, timedelta

from ..core import http
from ..core.markets import eod_meta
from ..core.models import NotFound, Sourced
from ..core.ratelimit import TokenBucket

NAME = "Frankfurter (ECB)"
BASE = "https://api.frankfurter.dev/v1"


class Frankfurter:
    name = NAME

    def __init__(self):
        self.bucket = TokenBucket(NAME, rate=30, per=60, capacity=5)

    async def series(self, base: str, symbols: list[str], days: int = 10) -> Sourced:
        start = (date.today() - timedelta(days=days)).isoformat()
        r = await http.get(NAME, f"{BASE}/{start}..", params={"base": base, "symbols": ",".join(s for s in symbols if s != base)},
                           bucket=self.bucket)
        j = r.json()
        rates = j.get("rates") or {}
        if not rates:
            raise NotFound(NAME, "no reference rates returned")
        dates = sorted(rates)
        return Sourced({"base": base, "dates": dates, "rates": rates},
                       eod_meta(NAME, as_of=dates[-1], note="ECB euro foreign exchange reference rates, published ~16:00 CET on TARGET business days"))
