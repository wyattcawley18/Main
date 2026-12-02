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


# Fallback: the same par yield curve as republished by the Federal Reserve (H.15 "Treasury constant maturity"),
# from FRED's keyless CSV. Used when Treasury.gov's own download is unavailable. 2- and 4-month have no FRED series.
FRED_SERIES = {"1 Mo": "DGS1MO", "1.5 Month": "DGS1_5MO", "3 Mo": "DGS3MO", "6 Mo": "DGS6MO", "1 Yr": "DGS1", "2 Yr": "DGS2",
               "3 Yr": "DGS3", "5 Yr": "DGS5", "7 Yr": "DGS7", "10 Yr": "DGS10", "20 Yr": "DGS20", "30 Yr": "DGS30"}
FRED_NAME = "FRED (Fed H.15 Treasury constant maturity)"


async def year_from_fred(fred, y: int) -> Sourced:
    import asyncio
    labels = list(FRED_SERIES)
    res = await asyncio.gather(*(fred.observations_csv(FRED_SERIES[l], f"{y}-01-01") for l in labels), return_exceptions=True)
    by_date: dict[str, dict] = {}
    for l, r in zip(labels, res):
        if isinstance(r, Exception):
            continue
        for o in r.data:
            if o["date"].startswith(str(y)):
                by_date.setdefault(o["date"], {})[l] = o["value"]
    rows = [{"date": d, "yields": {col: v.get(col) for col, _ in TENORS}} for d, v in sorted(by_date.items()) if v.get("10 Yr") is not None]
    if not rows:
        raise NotFound(FRED_NAME, f"no constant-maturity yields for {y}")
    return Sourced(rows, eod_meta(FRED_NAME, as_of=rows[-1]["date"],
                                  note="Treasury par yields as published in the Fed's H.15 release (FRED); Treasury.gov download unavailable. "
                                       "2- and 4-month tenors are not in H.15."))
