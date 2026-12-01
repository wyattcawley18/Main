"""State Street SPDR daily fund holdings (official issuer files, no key):
SPY = S&P 500 constituents & weights; the 11 Select Sector SPDRs give each member's GICS sector."""
from __future__ import annotations

import asyncio
import io
from datetime import datetime

from ..core import http
from ..core.markets import eod_meta
from ..core.models import NotFound, ProviderDown, Sourced
from ..core.ratelimit import TokenBucket

NAME = "State Street SPDR holdings"
URL = "https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{t}.xlsx"
SECTOR_FUNDS = {
    "XLK": "Information Technology", "XLF": "Financials", "XLV": "Health Care", "XLY": "Consumer Discretionary",
    "XLP": "Consumer Staples", "XLE": "Energy", "XLI": "Industrials", "XLB": "Materials", "XLU": "Utilities",
    "XLRE": "Real Estate", "XLC": "Communication Services",
}


def fund_name(content: bytes) -> str | None:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        for r in wb.active.iter_rows(values_only=True, max_row=3):
            if r and r[0] == "Fund Name:":
                return str(r[1])
    except Exception:
        return None
    return None


def parse_holdings(content: bytes) -> tuple[str | None, list[dict]]:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:
        raise ProviderDown(NAME, f"holdings file unreadable ({type(e).__name__})")
    rows = list(wb.active.iter_rows(values_only=True))
    as_of = None
    header_idx = None
    for i, r in enumerate(rows[:15]):
        if r and r[0] == "Holdings:" and r[1]:
            try:
                as_of = datetime.strptime(str(r[1]).replace("As of ", "").strip(), "%d-%b-%Y").date().isoformat()
            except ValueError:
                pass
        if r and r[0] == "Name" and "Ticker" in r:
            header_idx = i
            break
    if header_idx is None:
        raise ProviderDown(NAME, "unexpected holdings file layout")
    hdr = list(rows[header_idx])
    out = []
    for r in rows[header_idx + 1:]:
        if not r or not r[1] or not isinstance(r[hdr.index("Weight")], (int, float)):
            continue
        t = str(r[1]).strip()
        if not t or t in ("-", "CASH_USD") or " " in t:
            continue
        cusip = str(r[hdr.index("Identifier")]).strip().upper() if "Identifier" in hdr and r[hdr.index("Identifier")] else None
        shares = r[hdr.index("Shares Held")] if "Shares Held" in hdr else None
        out.append({"ticker": t, "name": r[0], "weight": float(r[hdr.index("Weight")]),
                    "cusip": cusip if cusip and len(cusip) == 9 else None,
                    "shares": float(shares) if isinstance(shares, (int, float)) else None})
    return as_of, out


class SSGA:
    name = NAME

    def __init__(self):
        self.bucket = TokenBucket(NAME, rate=30, per=60, capacity=12)

    async def holdings(self, fund: str) -> tuple[str | None, list[dict]]:
        r = await http.get(NAME, URL.format(t=fund.lower()), headers={"User-Agent": "Mozilla/5.0"}, bucket=self.bucket, bucket_wait=10)
        if "spreadsheet" not in r.headers.get("content-type", ""):
            raise ProviderDown(NAME, f"{fund} holdings file not returned (got {r.headers.get('content-type', '?')})")
        return await asyncio.to_thread(parse_holdings, r.content)

    async def fund_file(self, fund: str) -> Sourced:
        """Any SPDR fund's official daily holdings (name, ticker, CUSIP, weight %, shares)."""
        r = await http.get(NAME, URL.format(t=fund.lower()), headers={"User-Agent": "Mozilla/5.0"}, bucket=self.bucket, bucket_wait=10)
        if "spreadsheet" not in r.headers.get("content-type", ""):
            raise NotFound(NAME, f"State Street publishes no holdings file for {fund}")
        as_of, rows = await asyncio.to_thread(parse_holdings, r.content)
        if not rows:
            raise NotFound(NAME, f"empty holdings file for {fund}")
        name = await asyncio.to_thread(fund_name, r.content)
        return Sourced({"fund_name": name, "as_of": as_of, "holdings": rows},
                       eod_meta(NAME, as_of=as_of, note=f"Official State Street daily holdings file for {fund}"))

    async def sp500(self) -> Sourced:
        as_of, spy = await self.holdings("SPY")
        if not spy:
            raise NotFound(NAME, "empty SPY holdings")
        sector_of: dict[str, str] = {}
        results = await asyncio.gather(*(self.holdings(f) for f in SECTOR_FUNDS), return_exceptions=True)
        for fund, res in zip(SECTOR_FUNDS, results):
            if isinstance(res, Exception):
                continue
            for h in res[1]:
                sector_of.setdefault(h["ticker"], SECTOR_FUNDS[fund])
        members = [{**h, "sector": sector_of.get(h["ticker"])} for h in spy]
        missing = sum(1 for m in members if not m["sector"])
        note = "Constituents & weights: SPY daily holdings; GICS sector: Select Sector SPDR holdings"
        if missing:
            note += f" ({missing} without a sector-fund match)"
        return Sourced(members, eod_meta(NAME, as_of=as_of, note=note))
