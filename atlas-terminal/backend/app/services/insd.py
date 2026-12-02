"""INSD: market-wide insider transactions from SEC Form 4 filings.

* Live: EDGAR "latest filings" Atom feed for form 4 (owner filings), polled every 2 minutes.
* Backfill: EDGAR daily index for the last few business days, fetched slowly in the background
  (≈3 requests/second, inside SEC's 10/second fair-access limit; shares the SEC limiter).
* Each filing's full text contains the ownershipDocument XML, which is parsed here.
Coverage grows while the terminal runs; the UI shows exactly which window has been collected.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..core.db import get_db
from ..core.models import ProviderError, iso, utcnow
from ..core.ratelimit import TokenBucket
from ..providers.registry import P

log = logging.getLogger("atlas.insd")
NYZ = ZoneInfo("America/New_York")
POLL_SECONDS = 120
BACKFILL_DAYS = 3
CODES = {"P": "Open-market purchase", "S": "Open-market sale", "A": "Grant/award", "M": "Option exercise", "F": "Tax withholding",
         "G": "Gift", "D": "Disposition to issuer", "C": "Conversion", "X": "Option exercise", "J": "Other", "W": "Will/inheritance",
         "I": "Discretionary", "V": "Voluntary report", "K": "Equity swap", "L": "Small acquisition", "Z": "Voting trust", "E": "Expiration"}


def _strip(t: str) -> str:
    return t.rsplit("}", 1)[-1]


def _t(el, path: list[str]):
    cur = el
    for name in path:
        nxt = None
        for c in list(cur):
            if _strip(c.tag) == name:
                nxt = c
                break
        if nxt is None:
            return None
        cur = nxt
    if cur is None:
        return None
    if len(cur) and _strip(cur[0].tag) == "value":
        cur = cur[0]
    return cur.text.strip() if cur.text and cur.text.strip() else None


def _f(x):
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


def parse_form4(text: str, accession: str, filed: str | None) -> list[dict]:
    m = re.search(r"<ownershipDocument>.*?</ownershipDocument>", text, flags=re.S)
    if not m:
        return []
    root = ET.fromstring(m.group(0))
    issuer = next((c for c in root if _strip(c.tag) == "issuer"), None)
    owners = [c for c in root if _strip(c.tag) == "reportingOwner"]
    names, roles, titles, owner_cik = [], set(), [], None
    for o in owners:
        names.append(_t(o, ["reportingOwnerId", "rptOwnerName"]) or "?")
        owner_cik = owner_cik or _f(_t(o, ["reportingOwnerId", "rptOwnerCik"]))
        for flag, label in (("isDirector", "Director"), ("isOfficer", "Officer"), ("isTenPercentOwner", "10% owner"), ("isOther", "Other")):
            if (_t(o, ["reportingOwnerRelationship", flag]) or "").lower() in ("1", "true"):
                roles.add(label)
        t = _t(o, ["reportingOwnerRelationship", "officerTitle"])
        if t:
            titles.append(t)
    base = {"accession": accession, "filed": filed, "issuer_cik": int(_f(_t(issuer, ["issuerCik"])) or 0) if issuer is not None else None,
            "issuer": _t(issuer, ["issuerName"]) if issuer is not None else None,
            "ticker": ((_t(issuer, ["issuerTradingSymbol"]) or "").upper().strip() or None) if issuer is not None else None,
            "owner": "; ".join(names), "owner_cik": int(owner_cik) if owner_cik else None,
            "roles": ", ".join(sorted(roles)) or None, "title": "; ".join(titles) or None}
    out = []
    for table, deriv in (("nonDerivativeTable", 0), ("derivativeTable", 1)):
        tb = next((c for c in root if _strip(c.tag) == table), None)
        if tb is None:
            continue
        for tx in tb:
            if not _strip(tx.tag).endswith("Transaction"):
                continue
            shares = _f(_t(tx, ["transactionAmounts", "transactionShares"]))
            price = _f(_t(tx, ["transactionAmounts", "transactionPricePerShare"]))
            out.append({**base, "derivative": deriv, "security": _t(tx, ["securityTitle"]),
                        "tx_date": _t(tx, ["transactionDate"]), "code": _t(tx, ["transactionCoding", "transactionCode"]),
                        "acq_disp": _t(tx, ["transactionAmounts", "transactionAcquiredDisposedCode"]),
                        "shares": shares, "price": price if price else None,
                        "value": shares * price if shares and price else None,
                        "owned_after": _f(_t(tx, ["postTransactionAmounts", "sharesOwnedFollowingTransaction"])),
                        "ownership": _t(tx, ["ownershipNature", "directOrIndirectOwnership"])})
    return out


def parse_feed(atom: str) -> list[dict]:
    root = ET.fromstring(atom)
    seen, out = set(), []
    for e in root:
        if _strip(e.tag) != "entry":
            continue
        link = next((c.get("href") for c in e if _strip(c.tag) == "link"), "") or ""
        m = re.search(r"/data/(\d+)/(\d{18})/(\d{10}-\d{2}-\d{6})-index", link)
        if not m or m.group(3) in seen:
            continue
        seen.add(m.group(3))
        updated = next((c.text for c in e if _strip(c.tag) == "updated"), None)
        out.append({"accession": m.group(3), "path": f"edgar/data/{m.group(1)}/{m.group(2)}/{m.group(3)}.txt",
                    "filed": (updated or "")[:10] or None})
    return out


def parse_daily_index(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        if not (line.startswith("4 ") or line.startswith("4/A ")):
            continue
        m = re.search(r"(\d{8})\s+(edgar/data/\S+\.txt)\s*$", line)
        if m:
            d = m.group(1)
            out.append({"accession": m.group(2).rsplit("/", 1)[1][:-4], "path": m.group(2), "filed": f"{d[:4]}-{d[4:6]}-{d[6:]}"})
    return out


# ------------------------------------------------------------------ collector
class Collector:
    def __init__(self) -> None:
        self.task: asyncio.Task | None = None
        self.bucket = TokenBucket("SEC EDGAR (Form 4 backfill)", rate=3, per=1, capacity=3)
        self.state = {"running": False, "last_poll": None, "last_error": None, "backfill": {}, "queued": 0, "parsed": 0}
        self.queue: asyncio.Queue | None = None
        self.alert_broadcast = None

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            self.task = None

    async def _known(self, accs: list[str]) -> set[str]:
        if not accs:
            return set()
        q = ",".join("?" * len(accs))
        rows = await get_db().fetchall(f"SELECT accession FROM insider_filings WHERE accession IN ({q})", accs)
        return {r["accession"] for r in rows}

    async def ingest(self, items: list[dict], live: bool) -> int:
        n = 0
        known = await self._known([i["accession"] for i in items])
        for it in items:
            if it["accession"] in known:
                continue
            await self.bucket.acquire(max_wait=30)
            try:
                text = await P.sec.full_text(it["path"])
                rows = parse_form4(text, it["accession"], it["filed"])
                status, err = "ok", None
            except ProviderError as e:
                rows, status, err = [], "error", e.reason
            except ET.ParseError as e:
                rows, status, err = [], "error", f"XML parse error: {e}"
            db = get_db()
            async with db.tx() as c:
                await c.execute("INSERT OR REPLACE INTO insider_filings(accession, path, filed, status, error, fetched) VALUES(?,?,?,?,?,?)",
                                (it["accession"], it["path"], it["filed"], status, err, time.time()))
                for r in rows:
                    await c.execute("INSERT INTO insider_tx(accession, filed, issuer_cik, issuer, ticker, owner, owner_cik, roles, title, code, "
                                    "acq_disp, tx_date, shares, price, value, owned_after, ownership, security, derivative) "
                                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                    tuple(r.get(k) for k in ("accession", "filed", "issuer_cik", "issuer", "ticker", "owner", "owner_cik", "roles",
                                                             "title", "code", "acq_disp", "tx_date", "shares", "price", "value", "owned_after",
                                                             "ownership", "security", "derivative")))
            n += 1
            self.state["parsed"] += 1
            if live and rows:
                await self._maybe_alert(rows)
        return n

    async def poll_live(self) -> None:
        try:
            atom = await P.sec.current_feed("4", 100)
            items = parse_feed(atom)
            await self.ingest(items, live=True)
            self.state["last_poll"] = iso(utcnow())
            self.state["last_error"] = None
        except ProviderError as e:
            self.state["last_error"] = e.reason
        except ET.ParseError as e:
            self.state["last_error"] = f"feed parse error: {e}"

    async def backfill(self, days: int = BACKFILL_DAYS) -> None:
        d = utcnow().astimezone(NYZ).date()
        done = 0
        while done < days:
            if d.weekday() < 5:  # SEC publishes daily indexes for business days
                key = d.isoformat()
                if d == utcnow().astimezone(NYZ).date():
                    self.state["backfill"][key] = "live feed (SEC publishes the daily index after the day ends)"
                    done += 1
                    d -= timedelta(days=1)
                    continue
                if self.state["backfill"].get(key) != "done":
                    try:
                        items = parse_daily_index(await P.sec.daily_index(key))
                    except ProviderError as e:
                        self.state["backfill"][key] = ("no index (market holiday or not yet published)" if e.kind in ("not_found", "unsupported")
                                                       else f"unavailable: {e.reason}")
                        items = None
                    if items is not None:
                        self.state["backfill"][key] = f"0/{len(items)}"
                        for i in range(0, len(items), 25):
                            await self.ingest(items[i:i + 25], live=False)
                            self.state["backfill"][key] = f"{min(i + 25, len(items))}/{len(items)}"
                            if time.time() - (self._last_live or 0) > POLL_SECONDS:  # keep the live feed current during long backfills
                                self._last_live = time.time()
                                await self.poll_live()
                        self.state["backfill"][key] = "done"
                done += 1
            d -= timedelta(days=1)

    _last_live: float | None = None

    async def _run(self) -> None:
        self.state["running"] = True
        try:
            while True:
                self._last_live = time.time()
                await self.poll_live()
                try:
                    await self.backfill()
                except Exception:
                    log.exception("insider backfill failed")
                await asyncio.sleep(POLL_SECONDS)
        finally:
            self.state["running"] = False

    async def _maybe_alert(self, rows: list[dict]) -> None:
        from .alerting import alert_engine
        await alert_engine.on_insider(rows)


collector = Collector()


# ------------------------------------------------------------------ queries
async def _insider_alert_row() -> dict | None:
    return await get_db().fetchone("SELECT * FROM alerts WHERE kind='insider_buy' ORDER BY id LIMIT 1")


async def alert_config() -> dict:
    """INSD's alert switch is the (first) 'insider purchase' alert in ALRT, so both screens show the same setting."""
    r = await _insider_alert_row()
    if not r:
        return {"enabled": False, "min_value": 100_000.0}
    p = json.loads(r.get("params") or "{}") or {}
    return {"enabled": bool(r["active"]), "min_value": float(p.get("min_value", r["value"] or 0)), "alert_id": r["id"]}


async def set_alert_config(enabled: bool, min_value: float) -> None:
    from .alerting import alert_engine, insert_alert
    if min_value < 0:
        raise ValueError("minimum value must be ≥ 0")
    r = await _insider_alert_row()
    if r:
        await get_db().execute("UPDATE alerts SET active=?, value=?, params=? WHERE id=?",
                               (1 if enabled else 0, float(min_value), json.dumps({"min_value": float(min_value)}), r["id"]))
        await alert_engine.reload()
    else:
        aid = await insert_alert("*HOLDINGS", "insider_buy", float(min_value), "from INSD", {"min_value": float(min_value)}, {})
        if not enabled:
            await get_db().execute("UPDATE alerts SET active=0 WHERE id=?", (aid,))
            await alert_engine.reload()


async def my_symbols(scope: str) -> set[str]:
    db = get_db()
    syms: set[str] = set()
    if scope in ("watchlists", "mine"):
        syms |= {r["symbol"] for r in await db.fetchall("SELECT DISTINCT symbol FROM watchlist_items")}
    if scope in ("holdings", "mine"):
        syms |= {r["symbol"] for r in await db.fetchall("SELECT DISTINCT symbol FROM positions")}
        syms |= {r["symbol"] for r in await db.fetchall("SELECT DISTINCT symbol FROM paper_positions")}
    return syms


async def feed(code: str | None = "P", min_value: float = 0, scope: str = "all", days: int = 30, ticker: str | None = None,
               clusters_only: bool = False, include_derivative: bool = False, limit: int = 2000) -> dict:
    db = get_db()
    since = (date.today() - timedelta(days=days)).isoformat()
    where = ["(tx_date >= ? OR (tx_date IS NULL AND filed >= ?))"]
    params: list = [since, since]
    if code:
        where.append("code = ?")
        params.append(code)
    if min_value:
        where.append("value >= ?")
        params.append(min_value)
    if not include_derivative:
        where.append("derivative = 0")
    if ticker:
        where.append("ticker = ?")
        params.append(ticker)
    if scope != "all":
        syms = sorted(await my_symbols(scope))
        if not syms:
            return {**await coverage(), "rows": [], "clusters": [], "note": f"No symbols in your {scope} yet"}
        where.append(f"ticker IN ({','.join('?' * len(syms))})")
        params += syms
    rows = await db.fetchall(f"SELECT * FROM insider_tx WHERE {' AND '.join(where)} ORDER BY filed DESC, tx_date DESC, id DESC LIMIT ?",
                             (*params, limit))
    # cluster buys: 3+ distinct insiders with open-market purchases in the same ticker within 30 days
    cl = await db.fetchall(
        "SELECT ticker, MAX(issuer) AS issuer, COUNT(DISTINCT owner) AS insiders, SUM(value) AS total_value, MIN(tx_date) AS first, MAX(tx_date) AS last "
        "FROM insider_tx WHERE code='P' AND derivative=0 AND tx_date >= ? AND ticker IS NOT NULL GROUP BY ticker HAVING COUNT(DISTINCT owner) >= 3 "
        "ORDER BY insiders DESC, total_value DESC", ((date.today() - timedelta(days=30)).isoformat(),))
    cluster_set = {c["ticker"] for c in cl}
    for r in rows:
        r["code_desc"] = CODES.get(r["code"] or "", r["code"])
        r["cluster"] = r["ticker"] in cluster_set
    if clusters_only:
        rows = [r for r in rows if r["cluster"]]
    return {**await coverage(), "rows": rows, "clusters": cl}


async def coverage() -> dict:
    db = get_db()
    c = await db.fetchone("SELECT MIN(filed) AS first, MAX(filed) AS last, COUNT(*) AS filings, "
                          "SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors FROM insider_filings")
    t = await db.fetchone("SELECT COUNT(*) AS n FROM insider_tx")
    return {"coverage": {"first_filed": c["first"], "last_filed": c["last"], "filings": c["filings"], "errors": c["errors"] or 0,
                         "transactions": t["n"]}, "collector": collector.state, "alert": await alert_config(),
            "source": "SEC EDGAR Form 4 (latest-filings feed + daily index)"}
