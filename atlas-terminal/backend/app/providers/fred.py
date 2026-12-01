"""FRED (St. Louis Fed). With FRED_API_KEY: series metadata, search, release calendar.
Without a key: series observations from FRED's public graph CSV (same data, fewer features)."""
from __future__ import annotations

import csv
import io

from ..config import settings
from ..core import http
from ..core.markets import eod_meta
from ..core.models import MissingKey, NotFound, Sourced
from ..core.ratelimit import TokenBucket

NAME = "FRED"
API = "https://api.stlouisfed.org/fred"
CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"


class FRED:
    name = NAME

    def __init__(self, key: str | None = None):
        self.key = settings.fred_key if key is None else key
        self.bucket = TokenBucket(NAME, rate=100, per=60, capacity=10)

    async def _api(self, path: str, **params):
        if not self.key:
            raise MissingKey(NAME, "FRED_API_KEY not set in .env (needed for search, metadata and the release calendar)")
        r = await http.get(NAME, f"{API}{path}", params={**params, "api_key": self.key, "file_type": "json"}, bucket=self.bucket,
                           not_found_on_404=True)
        j = r.json()
        if isinstance(j, dict) and j.get("error_code"):
            raise NotFound(NAME, j.get("error_message", "error")[:150])
        return j

    async def series_info(self, series_id: str) -> Sourced:
        j = await self._api("/series", series_id=series_id)
        s = (j.get("seriess") or [None])[0]
        if not s:
            raise NotFound(NAME, f"unknown series {series_id}")
        return Sourced(s, eod_meta(NAME, as_of=s.get("last_updated", "")[:10] or None))

    async def observations(self, series_id: str, start: str | None = None) -> Sourced:
        params = {"series_id": series_id}
        if start:
            params["observation_start"] = start
        j = await self._api("/series/observations", **params)
        obs = [{"date": o["date"], "value": float(o["value"])} for o in j.get("observations") or [] if o.get("value") not in (".", "", None)]
        if not obs:
            raise NotFound(NAME, f"no observations for {series_id}")
        return Sourced(obs, eod_meta(NAME, as_of=obs[-1]["date"], note="FRED API"))

    async def observations_csv(self, series_id: str, start: str | None = None) -> Sourced:
        params = {"id": series_id}
        if start:
            params["cosd"] = start
        r = await http.get("FRED (graph CSV)", CSV, params=params, bucket=self.bucket)
        if "text/csv" not in r.headers.get("content-type", "") and not r.text.startswith(("observation_date", "DATE")):
            raise NotFound(NAME, f"unknown series {series_id}")
        obs = []
        for row in csv.reader(io.StringIO(r.text)):
            if len(row) < 2 or row[0] in ("observation_date", "DATE"):
                continue
            try:
                obs.append({"date": row[0], "value": float(row[1])})
            except ValueError:
                continue  # "." = missing observation in FRED CSVs
        if not obs:
            raise NotFound(NAME, f"no observations for {series_id}")
        return Sourced(obs, eod_meta(NAME, as_of=obs[-1]["date"], note="FRED public graph CSV (keyless)"))

    async def search(self, text: str) -> Sourced:
        j = await self._api("/series/search", search_text=text, limit=50, order_by="popularity", sort_order="desc")
        return Sourced(j.get("seriess") or [], eod_meta(NAME))

    async def release_dates(self, start: str, end: str) -> Sourced:
        j = await self._api("/releases/dates", realtime_start=start, realtime_end=end,
                            include_release_dates_with_no_data="true", limit=1000, sort_order="asc")
        return Sourced(j.get("release_dates") or [], eod_meta(NAME, note="FRED release calendar"))

    async def series_release(self, series_id: str) -> Sourced:
        j = await self._api("/series/release", series_id=series_id)
        rel = (j.get("releases") or [None])[0]
        if not rel:
            raise NotFound(NAME, f"no release for {series_id}")
        return Sourced(rel, eod_meta(NAME))

    async def release_schedule(self, release_id: int, start: str) -> Sourced:
        """Scheduled dates of one release from `start` on (FRED publishes the official calendar ahead)."""
        j = await self._api("/release/dates", release_id=release_id, realtime_start=start, realtime_end="9999-12-31",
                            include_release_dates_with_no_data="true", sort_order="asc", limit=50)
        dates = [d["date"] for d in j.get("release_dates") or [] if d.get("date") and d["date"] >= start]
        return Sourced(dates, eod_meta(NAME, note="FRED release calendar"))
