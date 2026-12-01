"""ETF: holdings look-through. Official issuer file where automated downloads are allowed (State Street SPDR),
otherwise the fund's latest public SEC N-PORT filing (quarter-end holdings, filed ~60 days later — the lag is shown).
Also: overlap between two ETFs and "my exposure" (PORT positions looked through into ETF constituents, computed)."""
from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from datetime import date

from ..core.cache import TTL, fetch
from ..core.markets import eod_meta
from ..core.models import DataUnavailable, NotFound, Sourced
from ..providers.registry import P
from . import inst

SPDR_TRUST_CIKS = {1064641, 1064642, 1168164}        # Select Sector SPDR Trust, SPDR Series Trust, SPDR Index Shares Funds
SPDR_UITS = {"SPY", "DIA", "MDY"}                    # unit investment trusts: no N-PORT, but State Street files exist
ASSET_CAT = {"EC": "Equity", "EP": "Preferred equity", "DBT": "Debt", "STIV": "Cash / short-term", "DE": "Derivative",
             "RA": "Repurchase agreement", "LON": "Loan", "ABS-MBS": "Mortgage-backed", "ABS-O": "Asset-backed", "OTHER": "Other"}
SECTOR_LOOKUPS = 15
# Yahoo profiles use Morningstar sector names; shown under the matching GICS sector name (labelled as such)
YAHOO_TO_GICS = {"Technology": "Information Technology", "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
                 "Financial Services": "Financials", "Healthcare": "Health Care", "Basic Materials": "Materials"}                                  # Yahoo sector lookups per request for names outside the S&P 500 map
HOLDINGS_TTL = 12 * 3600
NPORT_TTL = 7 * 86400


# ------------------------------------------------------------------ parsing (unit-tested)
def _s(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name):
    for c in el:
        if _s(c.tag) == name:
            return c
    return None


def _txt(el, name):
    c = _child(el, name)
    return c.text.strip() if c is not None and c.text and c.text.strip() else None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_nport(xml: bytes) -> dict:
    root = ET.fromstring(xml)
    gen = next((e for e in root.iter() if _s(e.tag) == "genInfo"), None)
    fund = next((e for e in root.iter() if _s(e.tag) == "fundInfo"), None)
    rows = []
    for it in root.iter():
        if _s(it.tag) != "invstOrSec":
            continue
        ids = _child(it, "identifiers")
        ticker = isin = None
        if ids is not None:
            for i in ids:
                if _s(i.tag) == "ticker":
                    ticker = (i.get("value") or "").strip().upper() or None
                elif _s(i.tag) == "isin":
                    isin = i.get("value")
        cusip = (_txt(it, "cusip") or "").upper()
        cat = _txt(it, "assetCat")
        if cat is None:
            cond = _child(it, "assetConditional")
            cat = cond.get("assetCat") if cond is not None else None
        name = _txt(it, "name")
        rows.append({"name": name if name and name != "N/A" else _txt(it, "title"), "title": _txt(it, "title"),
                     "cusip": cusip if re.fullmatch(r"[0-9A-Z]{9}", cusip or "") and cusip != "000000000" else None,
                     "isin": isin, "file_ticker": ticker, "shares": _num(_txt(it, "balance")), "units": _txt(it, "units"),
                     "value_usd": _num(_txt(it, "valUSD")), "weight": _num(_txt(it, "pctVal")),
                     "asset_cat": cat, "country": _txt(it, "invCountry"), "payoff": _txt(it, "payoffProfile")})
    return {"series_name": _txt(gen, "seriesName") if gen is not None else None, "series_id": _txt(gen, "seriesId") if gen is not None else None,
            "period_end": _txt(gen, "repPdDate") if gen is not None else None,
            "net_assets": _num(_txt(fund, "netAssets")) if fund is not None else None, "rows": rows}


def breakdown(rows: list[dict], field: str, other_label: str) -> list[dict]:
    agg: dict[str, float] = {}
    for r in rows:
        if r.get("weight") is None:
            continue
        k = r.get(field) or other_label
        agg[k] = agg.get(k, 0.0) + r["weight"]
    return [{"name": k, "weight": v} for k, v in sorted(agg.items(), key=lambda x: -x[1]) if abs(v) >= 0.005]


def hkey(r: dict) -> str | None:
    return r.get("cusip") or (f"T:{r['ticker']}" if r.get("ticker") else None)


def overlap(a: list[dict], b: list[dict]) -> dict:
    """Weight overlap = Σ over common holdings of min(weight in A, weight in B). Holdings are matched by CUSIP, else ticker."""
    def index(rows):
        out: dict[str, dict] = {}
        for r in rows:
            k = hkey(r)
            if k and r.get("weight") is not None and r["weight"] > 0:
                if k in out:
                    out[k] = {**out[k], "weight": out[k]["weight"] + r["weight"]}
                else:
                    out[k] = r
        return out
    ia, ib = index(a), index(b)
    # ticker fallback when one side lacks CUSIPs
    tick_b = {r.get("ticker"): k for k, r in ib.items() if r.get("ticker")}
    common = []
    for k, ra in ia.items():
        kb = k if k in ib else tick_b.get(ra.get("ticker")) if ra.get("ticker") else None
        if kb and kb in ib:
            rb = ib[kb]
            common.append({"key": k, "ticker": ra.get("ticker") or rb.get("ticker"), "name": ra.get("name") or rb.get("name"),
                           "weight_a": ra["weight"], "weight_b": rb["weight"], "overlap": min(ra["weight"], rb["weight"])})
    common.sort(key=lambda r: -r["overlap"])
    return {"common": common, "n_common": len(common), "n_a": len(ia), "n_b": len(ib),
            "overlap_pct": sum(r["overlap"] for r in common),
            "a_in_b_pct": sum(r["weight_a"] for r in common), "b_in_a_pct": sum(r["weight_b"] for r in common)}


def look_through(positions: list[dict], fund_holdings: dict[str, dict]) -> dict:
    """positions: [{symbol, market_value, sector}] ; fund_holdings: symbol -> {"rows": [...], "as_of": str}.
    Returns single-stock and sector exposure, with each $ attributed directly or via the funds that hold it."""
    by: dict[str, dict] = {}
    sectors: dict[str, float] = {}
    total = sum(p["market_value"] for p in positions if p.get("market_value"))

    def add(key, name, sector, amt, via):
        e = by.setdefault(key, {"ticker": key if not key.startswith("CUSIP:") else None, "name": name, "sector": sector,
                                "direct": 0.0, "via_funds": 0.0, "via": {}})
        if via is None:
            e["direct"] += amt
        else:
            e["via_funds"] += amt
            e["via"][via] = e["via"].get(via, 0.0) + amt
        e["sector"] = e["sector"] or sector
        sectors[sector or "Unclassified"] = sectors.get(sector or "Unclassified", 0.0) + amt

    residual: dict[str, float] = {}
    for p in positions:
        mv = p.get("market_value")
        if not mv:
            continue
        fh = fund_holdings.get(p["symbol"])
        if not fh:
            add(p["symbol"], p.get("name"), p.get("sector"), mv, None)
            continue
        covered = 0.0
        for r in fh["rows"]:
            w = r.get("weight")
            if not w or w <= 0:
                continue
            if (r.get("asset_cat") or "EC") != "EC" or not (r.get("ticker") or r.get("cusip")):
                continue
            amt = mv * w / 100
            covered += w
            add(r.get("ticker") or f"CUSIP:{r['cusip']}", r.get("name"), r.get("sector"), amt, p["symbol"])
        rest = mv * max(0.0, 100 - covered) / 100
        if rest > 0:
            residual[p["symbol"]] = rest
            sectors["Non-equity / unmapped inside funds"] = sectors.get("Non-equity / unmapped inside funds", 0.0) + rest
    rows = []
    for e in by.values():
        tot = e["direct"] + e["via_funds"]
        rows.append({**e, "total": tot, "pct": tot / total * 100 if total else None,
                     "via": [{"fund": f, "value": v} for f, v in sorted(e["via"].items(), key=lambda x: -x[1])]})
    rows.sort(key=lambda r: -r["total"])
    return {"total": total, "rows": rows, "residual": [{"fund": f, "value": v} for f, v in residual.items()],
            "sectors": [{"name": k, "value": v, "pct": v / total * 100 if total else None} for k, v in sorted(sectors.items(), key=lambda x: -x[1])]}


# ------------------------------------------------------------------ data
_series_index: tuple[int, dict[str, dict]] | None = None


async def fund_series() -> dict[str, dict]:
    global _series_index
    s = await fetch("sec:fundtickers", TTL["symbols"], [("SEC EDGAR", P.sec.fund_tickers)], "SEC fund ticker list")
    if _series_index is None or _series_index[0] != id(s.data):
        _series_index = (id(s.data), {r["symbol"].upper(): r for r in s.data if r.get("symbol")})
    return _series_index[1]


async def _nport_src(symbol: str, series: dict) -> Sourced:
    fl = await P.sec.nport_filings(series["seriesId"])
    if not fl:
        raise NotFound("SEC EDGAR", f"no public N-PORT filings for {symbol} (series {series['seriesId']})")
    f = fl[0]
    acc = f["accession"]
    cik = f["cik"] or series["cik"]

    async def load():
        raw = await P.sec.filing_file(cik, acc, "primary_doc.xml")
        d = await asyncio.to_thread(parse_nport, raw)
        return Sourced(d, eod_meta("SEC EDGAR", as_of=d["period_end"]))
    doc = await fetch(f"nport:{acc}", 30 * 86400, [("SEC EDGAR", load)], f"N-PORT {acc}")
    d = doc.data
    lag = (date.fromisoformat(f["filed"]) - date.fromisoformat(d["period_end"])).days if f.get("filed") and d.get("period_end") else None
    return Sourced({"fund_name": d["series_name"], "as_of": d["period_end"], "filed": f["filed"], "accession": acc, "lag_days": lag,
                    "net_assets": d["net_assets"], "holdings": d["rows"], "source_kind": "N-PORT"},
                   eod_meta("SEC EDGAR", as_of=d["period_end"],
                            note=f"SEC Form N-PORT {acc}: holdings as of {d['period_end']}, filed {f['filed']} ({lag} days later)"))


async def raw_holdings(symbol: str) -> Sourced:
    symbol = symbol.upper()
    series = (await fund_series()).get(symbol)
    attempts = []
    if symbol in SPDR_UITS or (series and int(series["cik"]) in SPDR_TRUST_CIKS):
        async def spdr():
            s = await P.ssga.fund_file(symbol)
            return Sourced({**s.data, "source_kind": "issuer file", "filed": None, "lag_days": None}, s.meta)
        attempts.append(("State Street SPDR holdings", spdr))
    if series:
        attempts.append(("SEC EDGAR", lambda: _nport_src(symbol, series)))
    if not attempts:
        raise DataUnavailable(f"ETF holdings for {symbol}", [NotFound("SEC EDGAR", f"{symbol} is not an ETF or fund in SEC's fund list "
                                                                                     "(and has no State Street holdings file)").as_attempt()])
    return await fetch(f"etf:h:{symbol}", HOLDINGS_TTL, attempts, f"ETF holdings for {symbol}")


_sector_memo: dict[str, tuple[float, str | None]] = {}


async def _sector_cached(ticker: str, lookup) -> str | None:
    """Remembers each answer, including "no sector", for 6 h so repeat views don't wait on Yahoo again."""
    import time
    hit = _sector_memo.get(ticker)
    if hit and hit[0] > time.time():
        return hit[1]
    sec = await lookup(ticker)
    _sector_memo[ticker] = (time.time() + 6 * 3600, sec)
    return sec


async def _sp500_sectors() -> dict[str, str]:
    try:
        s = await fetch("sp500:members", TTL["fundamentals"], [("State Street SPDR holdings", P.ssga.sp500)], "S&P 500 constituents")
        return {m["ticker"]: m["sector"] for m in s.data if m.get("sector")}
    except DataUnavailable:
        return {}


async def holdings(symbol: str, map_now: bool = True, sector_lookups: int = SECTOR_LOOKUPS) -> dict:
    src = await raw_holdings(symbol)
    d = src.data
    rows = [dict(r) for r in d["holdings"]]
    # tickers: issuer file has them; N-PORT -> OpenFIGI (largest first)
    need = sorted([r for r in rows if not r.get("ticker") and r.get("cusip")], key=lambda r: -(r.get("weight") or 0))
    tmap = await inst.tickers_for([r["cusip"] for r in need], map_now=map_now) if need else {}
    for r in rows:
        if r.get("ticker"):
            r["ticker_status"] = "issuer file"
        elif r.get("cusip") in tmap:
            r["ticker"] = tmap[r["cusip"]]["ticker"]
            r["ticker_status"] = tmap[r["cusip"]]["status"]
        else:
            r["ticker_status"] = "no CUSIP in filing"
        r.setdefault("asset_cat", "EC")
        r["asset_label"] = ASSET_CAT.get(r["asset_cat"] or "", r["asset_cat"])
    # sectors: S&P 500 GICS map, then a few Yahoo lookups for the largest unclassified names
    gics = await _sp500_sectors()
    from .tools import _sector
    for r in rows:
        if r["asset_cat"] != "EC":
            r["sector"], r["sector_src"] = "Non-equity", None
        elif r.get("ticker") in gics:
            r["sector"], r["sector_src"] = gics[r["ticker"]], "GICS (Select Sector SPDR files)"
        else:
            r["sector"], r["sector_src"] = None, None
    todo = sorted([r for r in rows if r["asset_cat"] == "EC" and r["sector"] is None and r.get("ticker")],
                  key=lambda r: -(r.get("weight") or 0))[:sector_lookups]
    if todo:
        found = await asyncio.gather(*(_sector_cached(r["ticker"], _sector) for r in todo))
        for r, sec in zip(todo, found):
            if sec and not sec.startswith("Fund"):
                r["sector"] = YAHOO_TO_GICS.get(sec, sec)
                r["sector_src"] = f"Yahoo profile ('{sec}', Morningstar scheme) shown under the matching GICS sector"
    rows.sort(key=lambda r: -(r.get("weight") or 0))
    has_country = any(r.get("country") for r in rows)
    pending = sum(1 for r in rows if r.get("ticker_status") == "mapping pending")
    return {"symbol": symbol.upper(), "fund_name": d.get("fund_name"), "as_of": d.get("as_of"), "filed": d.get("filed"),
            "lag_days": d.get("lag_days"), "accession": d.get("accession"), "source_kind": d.get("source_kind"),
            "net_assets": d.get("net_assets"), "n_holdings": len(rows), "rows": rows,
            "sectors": breakdown(rows, "sector", "Unclassified"),
            "countries": breakdown(rows, "country", "Not reported") if has_country else None,
            "countries_na": None if has_country else "The issuer's holdings file has no country column (N-PORT filings do)",
            "sector_note": "Sector = GICS from State Street's Select Sector SPDR files for S&P 500 members; for up to "
                           f"{sector_lookups} other large holdings, Yahoo's profile sector (Morningstar scheme) under the matching GICS name; "
                           "the rest is Unclassified.",
            "mapping": {**inst.mapping_status(), "pending_rows": pending}, "meta": src.meta.to_dict()}


async def compare(a: str, b: str) -> dict:
    ha, hb = await asyncio.gather(holdings(a, sector_lookups=0), holdings(b, sector_lookups=0))
    ov = overlap(ha["rows"], hb["rows"])
    return {"a": {k: ha[k] for k in ("symbol", "fund_name", "as_of", "source_kind", "n_holdings", "meta", "lag_days")},
            "b": {k: hb[k] for k in ("symbol", "fund_name", "as_of", "source_kind", "n_holdings", "meta", "lag_days")},
            **ov, "formula": "overlap = Σ min(weight in A, weight in B) over holdings in both (matched by CUSIP, else ticker)",
            "warning": "Holdings dates differ — overlap compares snapshots from different days" if ha["as_of"] != hb["as_of"] else None}


async def my_exposure(portfolio: str = "Main") -> dict:
    from .tools import portfolio as port
    pf = await port(portfolio)
    pos = [h for h in pf["holdings"] if h.get("priced") and h.get("market_value")]
    funds: dict[str, dict] = {}
    notes: dict[str, str] = {}
    series = await fund_series()

    async def try_fund(sym):
        if sym not in series and sym not in SPDR_UITS:
            return
        try:
            h = await holdings(sym, map_now=False, sector_lookups=5)
        except DataUnavailable as e:
            notes[sym] = f"fund holdings unavailable ({e.reason}) — counted as a single position"
            return
        funds[sym] = {"rows": h["rows"], "as_of": h["as_of"], "source": h["source_kind"], "lag_days": h["lag_days"]}
    await asyncio.gather(*(try_fund(p["symbol"]) for p in pos))
    gics = await _sp500_sectors()

    def direct_sector(p):
        if p["symbol"] in gics:
            return gics[p["symbol"]]
        sec = p.get("sector")
        return YAHOO_TO_GICS.get(sec, sec) if sec else None
    from .symbols import universe
    try:
        names = {r[0]: r[1] for r in (await universe())["rows"]}
    except DataUnavailable:
        names = {}
    lt = look_through([{"symbol": p["symbol"], "market_value": p["market_value"], "sector": direct_sector(p), "name": names.get(p["symbol"])}
                       for p in pos], funds)
    return {"portfolio": portfolio, **lt, "funds": [{"symbol": k, "as_of": v["as_of"], "source": v["source"], "lag_days": v["lag_days"]}
                                                     for k, v in funds.items()],
            "notes": notes, "unpriced": pf["totals"]["unpriced"],
            "formula": "exposure = direct position value + Σ over your ETFs (ETF value × holding weight ÷ 100)",
            "warning": "Computed from each ETF's latest available holdings snapshot (dates shown); weights drift daily."}
