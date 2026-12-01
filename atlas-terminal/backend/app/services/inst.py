"""INST: institutional 13F tracker from SEC EDGAR.

* Holdings come from each 13F-HR information table (XML), aggregated per CUSIP + put/call.
* Amendments (13F-HR/A) are applied per SEC rules: RESTATEMENT replaces the report, NEW HOLDINGS adds to it.
* Values: filings made from 3 Jan 2023 report whole dollars; earlier ones report thousands of dollars (×1000 here).
* 13F is due 45 days after quarter end, so holdings are a snapshot of the quarter end, published ~6 weeks later.
* CUSIP -> ticker via OpenFIGI (cached in SQLite). Unmapped rows keep issuer + CUSIP with "ticker N/A".
"""
from __future__ import annotations

import asyncio
import functools
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import date

from ..core.cache import fetch
from ..core.db import get_db
from ..core.markets import eod_meta
from ..core.models import DataUnavailable, NotFound, ProviderError, Sourced, iso, utcnow
from ..providers.registry import P

log = logging.getLogger("atlas.inst")
SHORTLIST = [
    (1067983, "Berkshire Hathaway"), (1350694, "Bridgewater Associates"), (1037389, "Renaissance Technologies"),
    (1336528, "Pershing Square Capital Management"), (1649339, "Scion Asset Management"), (1423053, "Citadel Advisors"),
    (102909, "Vanguard Group"), (2012383, "BlackRock"), (1697748, "ARK Investment Management"), (1167483, "Tiger Global Management"),
]
DOLLARS_FROM = "2023-01-03"
FILING_TTL = 30 * 86400        # a filed 13F never changes
LIST_TTL = 6 * 3600


def _strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(el, name):
    for c in el.iter():
        if _strip(c.tag) == name:
            return c
    return None


def _text(el, name, default=None):
    c = _find(el, name)
    return c.text.strip() if c is not None and c.text and c.text.strip() else default


def parse_info_table(xml: bytes) -> list[dict]:
    root = ET.fromstring(xml)
    rows = []
    for it in root.iter():
        if _strip(it.tag) != "infoTable":
            continue
        val = _text(it, "value")
        sh = _text(it, "sshPrnamt")
        rows.append({
            "issuer": _text(it, "nameOfIssuer"), "cls": _text(it, "titleOfClass"), "cusip": (_text(it, "cusip") or "").upper(),
            "value": float(val) if val else None, "shares": float(sh) if sh else None, "share_type": _text(it, "sshPrnamtType"),
            "put_call": (_text(it, "putCall") or "").upper() or None, "discretion": _text(it, "investmentDiscretion"),
        })
    return rows


def parse_primary(xml: bytes) -> dict:
    root = ET.fromstring(xml)
    period = _text(root, "reportCalendarOrQuarter") or _text(root, "periodOfReport")
    if period and re.match(r"\d\d-\d\d-\d{4}", period):
        m, d, y = period.split("-")
        period = f"{y}-{m}-{d}"
    amend = (_text(root, "isAmendment") or "").lower() in ("true", "1", "y")
    return {"period": period, "is_amendment": amend, "amendment_type": (_text(root, "amendmentType") or "").upper() or None,
            "entry_total": _text(root, "tableEntryTotal"), "value_total": _text(root, "tableValueTotal"),
            "manager": _text(root, "name")}


def aggregate(rows: list[dict], in_thousands: bool) -> list[dict]:
    agg: dict[tuple, dict] = {}
    k = 1000.0 if in_thousands else 1.0
    for r in rows:
        key = (r["cusip"], r["put_call"])
        a = agg.setdefault(key, {"cusip": r["cusip"], "put_call": r["put_call"], "issuer": r["issuer"], "cls": r["cls"],
                                 "share_type": r["share_type"], "value": 0.0, "shares": 0.0, "lines": 0, "discretion": set()})
        a["value"] += (r["value"] or 0) * k
        a["shares"] += r["shares"] or 0
        a["lines"] += 1
        if r["discretion"]:
            a["discretion"].add(r["discretion"])
    out = list(agg.values())
    for a in out:
        a["discretion"] = "/".join(sorted(a["discretion"])) or None
    return out


# ------------------------------------------------------------------ filings
async def filings(cik: int) -> list[dict]:
    s = await fetch(f"inst:filings3:{cik}", LIST_TTL,
                    [("SEC EDGAR", lambda: _filings_src(cik))], f"13F filings for CIK {cik}")
    return s.data


async def _filings_src(cik: int) -> Sourced:
    rows = await P.sec.submissions_all(cik, ("13F-HR", "13F-HR/A", "13F-NT", "13F-NT/A"), min_primary=6)
    if not any(r["form"].startswith("13F-HR") for r in rows):
        raise NotFound("SEC EDGAR", f"CIK {cik} has no 13F-HR filings" + (" (it files 13F-NT notices: its holdings are reported by other managers)" if rows else ""))
    return Sourced(rows, eod_meta("SEC EDGAR", as_of=rows[0]["filed"]))


async def load_filing(cik: int, accession: str, filed: str) -> dict:
    async def src():
        items = await P.sec.filing_index(cik, accession)
        names = [i["name"] for i in items if i["name"].lower().endswith(".xml")]
        primary_name = next((n for n in names if n.lower() == "primary_doc.xml"), None)
        info_names = [n for n in names if n != primary_name]
        if not info_names:
            raise NotFound("SEC EDGAR", f"no information table in filing {accession}")
        info = parse_info_table(await P.sec.filing_file(cik, accession, info_names[0]))
        prim = parse_primary(await P.sec.filing_file(cik, accession, primary_name)) if primary_name else {}
        thousands = filed < DOLLARS_FROM
        return Sourced({"rows": aggregate(info, thousands), "primary": prim, "units": "thousands of dollars (×1000 applied)" if thousands else "dollars",
                        "raw_lines": len(info), "accession": accession, "filed": filed, "info_file": info_names[0]},
                       eod_meta("SEC EDGAR", as_of=filed, note=f"13F information table {accession}"))
    s = await fetch(f"inst:filing:{accession}", FILING_TTL, [("SEC EDGAR", src)], f"13F filing {accession}")
    return s.data


async def holdings_for_period(cik: int, period: str, all_filings: list[dict]) -> dict:
    """Original 13F-HR for the period with its amendments applied in filing order."""
    fs = sorted([f for f in all_filings if f["period"] == period], key=lambda f: (f["filed"], f["accession"]))
    base = [f for f in fs if f["form"] == "13F-HR"]
    if not base:
        raise DataUnavailable(f"13F for {period}", [NotFound("SEC EDGAR", f"no original 13F-HR for {period}").as_attempt()])
    first = base[-1]
    cur = await load_filing(cik, first["accession"], first["filed"])
    rows = {(r["cusip"], r["put_call"]): dict(r) for r in cur["rows"]}
    applied = [{"accession": first["accession"], "form": first["form"], "filed": first["filed"], "type": "ORIGINAL"}]
    for f in fs:
        if f["form"] != "13F-HR/A" or f["filed"] < first["filed"]:
            continue
        try:
            a = await load_filing(cik, f["accession"], f["filed"])
        except DataUnavailable as e:
            applied.append({"accession": f["accession"], "form": f["form"], "filed": f["filed"], "type": "SKIPPED", "reason": e.reason})
            continue
        typ = a["primary"].get("amendment_type") or "UNKNOWN"
        if typ == "RESTATEMENT":
            rows = {(r["cusip"], r["put_call"]): dict(r) for r in a["rows"]}
        elif typ == "NEW HOLDINGS":
            for r in a["rows"]:
                k = (r["cusip"], r["put_call"])
                if k in rows:
                    rows[k]["value"] += r["value"]
                    rows[k]["shares"] += r["shares"]
                else:
                    rows[k] = dict(r)
        applied.append({"accession": f["accession"], "form": f["form"], "filed": f["filed"], "type": typ})
    last_filed = max(x["filed"] for x in applied)
    return {"period": period, "rows": list(rows.values()), "filings": applied, "filed": first["filed"], "last_filed": last_filed,
            "units": cur["units"]}


# ------------------------------------------------------------------ CUSIP -> ticker
_queue: dict[str, None] = {}     # ordered: most recently requested funds first
_mapper_task: asyncio.Task | None = None
_mapper_error: str | None = None


NEGATIVE_RECHECK = 30 * 86400   # "no listing found" is re-checked monthly (new listings, ADRs)


async def migrate_cins() -> None:
    """One-time: CINS codes (non-US issuers) were looked up as ID_CUSIP before; drop those false "not found" results."""
    db = get_db()
    if await db.kv_get("migr:cins_v1"):
        return
    await db.execute("DELETE FROM cusip_map WHERE found=0 AND substr(cusip,1,1) GLOB '[A-Za-z]'")
    await db.kv_set("migr:cins_v1", True)


async def cached_map(cusips: list[str]) -> dict[str, dict]:
    db = get_db()
    out = {}
    stale_before = time.time() - NEGATIVE_RECHECK
    for i in range(0, len(cusips), 500):
        chunk = cusips[i:i + 500]
        q = ",".join("?" * len(chunk))
        for r in await db.fetchall(f"SELECT * FROM cusip_map WHERE cusip IN ({q})", chunk):
            if r["found"] or (r["mapped_at"] or 0) >= stale_before:
                out[r["cusip"]] = r
    return out


async def _store_map(res: dict[str, dict | None]) -> None:
    db = get_db()
    now = time.time()
    async with db.tx() as c:
        for cusip, m in res.items():
            await c.execute("INSERT INTO cusip_map(cusip, ticker, name, exch, security_type, figi, found, mapped_at) VALUES(?,?,?,?,?,?,?,?) "
                            "ON CONFLICT(cusip) DO UPDATE SET ticker=excluded.ticker, name=excluded.name, exch=excluded.exch, "
                            "security_type=excluded.security_type, figi=excluded.figi, found=excluded.found, mapped_at=excluded.mapped_at",
                            (cusip, (m or {}).get("ticker"), (m or {}).get("name"), (m or {}).get("exch"), (m or {}).get("security_type"),
                             (m or {}).get("figi"), 1 if m else 0, now))


async def _mapper() -> None:
    global _mapper_error
    while _queue:
        batch = list(_queue)[: P.openfigi.jobs_per_request]
        try:
            res = await P.openfigi.map_cusips(batch, max_wait=60)
            await _store_map(res)
            _mapper_error = None
        except ProviderError as e:
            _mapper_error = e.reason
            await asyncio.sleep(20)
            continue
        except Exception as e:  # keep the worker alive
            _mapper_error = f"{type(e).__name__}: {e}"[:200]
            await asyncio.sleep(20)
            continue
        for c in batch:
            _queue.pop(c, None)


def enqueue(cusips: list[str]) -> None:
    """Newly requested CUSIPs jump ahead of older backlog (e.g. a huge Vanguard filing)."""
    global _mapper_task, _queue
    new = {c: None for c in cusips if c and len(c) == 9}
    _queue = {**new, **{c: None for c in _queue if c not in new}}
    if _queue and (_mapper_task is None or _mapper_task.done()):
        _mapper_task = asyncio.create_task(_mapper())


async def tickers_for(cusips_by_priority: list[str], map_now: bool = True) -> dict[str, dict]:
    """CUSIP -> {"ticker", "status"} for any caller (13F, N-PORT). Most important CUSIPs first: a few are mapped
    synchronously when the background mapper is idle, the rest are queued (they jump ahead of older backlog)."""
    cus = [c for c in dict.fromkeys(cusips_by_priority) if c and len(c) == 9 and c != "000000000"]
    mapped = await cached_map(cus)
    missing = [c for c in cus if c not in mapped]
    if missing:
        busy = _mapper_task is not None and not _mapper_task.done()
        if map_now and not busy:
            try:
                await _store_map(await P.openfigi.map_cusips(missing[: P.openfigi.jobs_per_request * 3], max_wait=2))
            except ProviderError:
                pass
            mapped = await cached_map(cus)
        enqueue([c for c in missing if c not in mapped])
    out = {}
    for c in cus:
        m = mapped.get(c)
        out[c] = {"ticker": m["ticker"] if m and m["found"] else None,
                  "status": "mapped" if m and m["found"] else ("no US listing in OpenFIGI" if m else "mapping pending")}
    return out


def mapping_status() -> dict:
    per_min = P.openfigi.bucket.rate
    return {"queued": len(_queue), "error": _mapper_error, "keyed": bool(P.openfigi.key),
            "eta_min": round(len(_queue) / (P.openfigi.jobs_per_request * per_min), 1) if _queue else 0}


# ------------------------------------------------------------------ views
def changes(cur: list[dict], prev: list[dict] | None) -> list[dict]:
    pm = {(r["cusip"], r["put_call"]): r for r in (prev or [])}
    seen = set()
    out = []
    for r in cur:
        k = (r["cusip"], r["put_call"])
        seen.add(k)
        p = pm.get(k)
        row = {**r, "prev_shares": p["shares"] if p else (None if prev is None else 0.0), "prev_value": p["value"] if p else None}
        if prev is None:
            row["change"] = None
        elif not p:
            row["change"] = "NEW"
        elif abs(r["shares"] - p["shares"]) < 1e-9:
            row["change"] = "UNCHANGED"
        else:
            row["change"] = "ADDED" if r["shares"] > p["shares"] else "REDUCED"
        row["share_change"] = None if prev is None else r["shares"] - (p["shares"] if p else 0.0)
        row["share_change_pct"] = (row["share_change"] / p["shares"] * 100) if p and p["shares"] else None
        out.append(row)
    if prev is not None:
        for k, p in pm.items():
            if k not in seen:
                out.append({**p, "value": 0.0, "shares": 0.0, "prev_shares": p["shares"], "prev_value": p["value"], "change": "SOLD OUT",
                            "share_change": -p["shares"], "share_change_pct": -100.0})
    return out


async def fund(cik: int, period: str | None = None, map_now: bool = True) -> dict:
    """`map_now`: try to map the largest unmapped positions before answering (only when the background mapper is idle,
    so a big backlog never makes the screen wait on the free-tier rate limit)."""
    fl = await filings(cik)
    periods = sorted({f["period"] for f in fl if f["period"] and f["form"] == "13F-HR"}, reverse=True)
    if not periods:
        raise DataUnavailable(f"13F for CIK {cik}", [NotFound("SEC EDGAR", "no 13F-HR report periods").as_attempt()])
    period = period if period in periods else periods[0]
    nt = sorted({f["period"] for f in fl if f["form"].startswith("13F-NT") and f["period"] and f["period"] > periods[0]}, reverse=True)
    notice = (f"No holdings report after {periods[0]}: for {', '.join(nt)} this filer submitted 13F-NT notices, meaning its holdings "
              f"are reported by other managers' 13F-HR filings. Search EDGAR for the related filer names to follow them.") if nt else None
    cur = await holdings_for_period(cik, period, fl)
    prev_period = next((p for p in periods if p < period), None)
    prev = None
    prev_err = None
    if prev_period:
        try:
            prev = await holdings_for_period(cik, prev_period, fl)
        except DataUnavailable as e:
            prev_err = e.reason
    rows = changes(cur["rows"], prev["rows"] if prev else None)
    total = sum(r["value"] for r in rows if r["change"] != "SOLD OUT")
    cusips = sorted({r["cusip"] for r in rows})
    mapped = await cached_map(cusips)
    missing = [c for c in cusips if c not in mapped]
    # map the largest positions first; the rest continue in the background
    if missing:
        miss = set(missing)
        best: dict[str, float] = {}
        for r in rows:
            if r["cusip"] in miss:
                best[r["cusip"]] = max(best.get(r["cusip"], 0.0), r["value"] or 0.0)
        by_val = [c for c, _ in sorted(best.items(), key=lambda x: -x[1])]
        mapper_busy = _mapper_task is not None and not _mapper_task.done()
        if map_now and not mapper_busy:
            try:
                await _store_map(await P.openfigi.map_cusips(by_val[: P.openfigi.jobs_per_request * 3], max_wait=2))
            except ProviderError:
                pass
            mapped = await cached_map(cusips)
        enqueue([c for c in by_val if c not in mapped])   # largest first; they jump ahead of older backlog
    for r in rows:
        m = mapped.get(r["cusip"])
        r["ticker"] = m["ticker"] if m and m["found"] else None
        r["ticker_status"] = "mapped" if m and m["found"] else ("no US listing in OpenFIGI" if m else "mapping pending")
        r["pct"] = r["value"] / total * 100 if total and r["change"] != "SOLD OUT" else None
    lag = (date.fromisoformat(cur["filed"]) - date.fromisoformat(period)).days
    entity = fl[0].get("entity")
    meta = eod_meta("SEC EDGAR", as_of=cur["last_filed"], note=f"13F-HR for quarter ending {period}, filed {cur['filed']} ({lag} days later)")
    counts = {k: sum(1 for r in rows if r["change"] == k) for k in ("NEW", "ADDED", "REDUCED", "SOLD OUT", "UNCHANGED")}
    return {"cik": cik, "name": entity, "period": period, "notice": notice, "periods": periods, "prev_period": prev_period, "prev_error": prev_err,
            "filed": cur["filed"], "lag_days": lag, "filings_applied": cur["filings"], "units": cur["units"],
            "total_value": total, "positions": sum(1 for r in rows if r["change"] != "SOLD OUT"), "counts": counts,
            "rows": rows, "mapping": mapping_status(), "meta": meta.to_dict(),
            "notes": ["13F shows long US-listed equity positions, options and convertibles at quarter end; shorts, cash and most non-US holdings are not reported.",
                      "Filed up to 45 days after quarter end — positions may have changed since.",
                      "Values from filings made before 3 Jan 2023 are in thousands of dollars and are converted here."]}


async def tracked() -> list[dict]:
    saved = await get_db().kv_get("inst:tracked")
    if saved is None:
        return [{"cik": c, "name": n} for c, n in SHORTLIST]
    return saved


async def set_tracked(items: list[dict]) -> None:
    clean = []
    seen = set()
    for i in items:
        c = int(i["cik"])
        if c not in seen:
            seen.add(c)
            clean.append({"cik": c, "name": str(i.get("name") or c)[:80]})
    await get_db().kv_set("inst:tracked", clean[:50])


async def search(text: str) -> list[dict]:
    res = await fetch(f"inst:search:{text.lower()}", 86400, [("SEC EDGAR", lambda: _search_src(text))], "EDGAR entity search")
    return res.data


async def _search_src(text: str) -> Sourced:
    rows = await P.sec.entity_search(text)
    return Sourced(rows[:25], eod_meta("SEC EDGAR", note="EDGAR entity search"))


_NAME_DROP = re.compile(r"\b(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|HOLDINGS?|GROUP|CL(ASS)?\s*[A-Z]|COM|NEW|THE|DEL|N\s*V|S\s*A|AG|SE|LP|LLC)\b")


@functools.lru_cache(maxsize=50_000)
def norm_name(s: str | None) -> str:
    s = re.sub(r"/[A-Z]{2,3}/?", " ", (s or "").upper())   # SEC state-of-incorporation suffix, e.g. "/DE/"
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = _NAME_DROP.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


async def holders_of(symbol: str) -> dict:
    """Reverse lookup across tracked funds: who holds / changed `symbol` in their latest 13F."""
    from .symbols import universe
    u = await universe()
    company = next((r[1] for r in u["rows"] if r[0] == symbol), None)
    cus = {r["cusip"] for r in await get_db().fetchall("SELECT cusip FROM cusip_map WHERE ticker=?", (symbol,))}
    target = norm_name(company) if company else None
    out, errors = [], {}
    funds = await tracked()
    sem = asyncio.Semaphore(3)   # SEC requests still go through the shared SEC token bucket

    async def one(f):
        async with sem:
            try:
                return f, await fund(f["cik"], map_now=False)
            except DataUnavailable as e:
                errors[f["name"]] = e.reason
                return f, None

    for f, v in await asyncio.gather(*(one(f) for f in funds)):
        if v is None:
            continue
        for r in v["rows"]:
            how = None
            if r["cusip"] in cus or r.get("ticker") == symbol:
                how = "CUSIP→ticker"
            elif target and norm_name(r["issuer"]) == target:
                how = "issuer name"
            if how:
                out.append({"fund": v["name"], "cik": f["cik"], "period": v["period"], "filed": v["filed"], "match": how, **{k: r.get(k) for k in (
                    "issuer", "cusip", "put_call", "value", "shares", "prev_shares", "change", "share_change", "share_change_pct", "pct")}})
    out.sort(key=lambda r: -(r["value"] or 0))
    return {"symbol": symbol, "company": company, "rows": out, "errors": errors, "funds_checked": len(await tracked()),
            "note": "Matched by CUSIP→ticker (OpenFIGI) or, when unmapped, by normalised issuer name. Only your tracked funds are searched."}
