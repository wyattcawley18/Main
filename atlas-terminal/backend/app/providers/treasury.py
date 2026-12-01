"""U.S. Treasury daily par yield curve (CSV, no key). Published once per business day."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from ..core import http
from ..core.markets import eod_meta
from ..core.models import NotFound, Sourced
from ..core.ratelimit import TokenBucket

NAME = "U.S. Treasury"
URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all"
TENORS = [("1 Mo", 1 / 12), ("1.5 Month", 1.5 / 12), ("2 Mo", 2 / 12), ("3 Mo", 0.25), ("4 Mo", 4 / 12), ("6 Mo", 0.5),
          ("1 Yr", 1), ("2 Yr", 2), ("3 Yr", 3), ("5 Yr", 5), ("7 Yr", 7), ("10 Yr", 10), ("20 Yr", 20), ("30 Yr", 30)]


class Treasury:
    name = NAME

    def __init__(self):
        self.bucket = TokenBucket(NAME, rate=30, per=60, capacity=5)

    async def year(self, y: int) -> Sourced:
        r = await http.get(NAME, URL.format(y=y), params={"type": "daily_treasury_yield_curve",
                                                         "field_tdr_date_value": str(y), "page": "", "_format": "csv"},
                           bucket=self.bucket, timeout=45)  # treasury.gov is slow (~20s per yearly CSV)
        rows = []
        for rec in csv.DictReader(io.StringIO(r.text)):
            try:
                d = datetime.strptime(rec["Date"], "%m/%d/%Y").date().isoformat()
            except (KeyError, ValueError):
                continue
            yields = {}
            for col, _yrs in TENORS:
                v = (rec.get(col) or "").strip()
                yields[col] = float(v) if v not in ("", "N/A") else None
            rows.append({"date": d, "yields": yields})
        if not rows:
            raise NotFound(NAME, f"no yield curve data for {y}")
        rows.sort(key=lambda x: x["date"])
        return Sourced(rows, eod_meta(NAME, as_of=rows[-1]["date"], note="Daily Treasury par yield curve rates (%)"))
