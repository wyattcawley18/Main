"""BRIEF: morning briefing — facts and data only (no commentary, opinions or predictions). Generated on demand and
automatically on weekdays at a configurable New York time (default 08:30); each brief is saved by date. Every item
carries its source and data timestamp; a section that can't be filled says why."""
from __future__ import annotations

import asyncio
import html
import json
import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..core.db import get_db
from ..core.models import DataUnavailable, iso, utcnow

log = logging.getLogger("atlas.brief")
NY = ZoneInfo("America/New_York")
FUTURES = [("ES=F", "S&P 500 futures"), ("NQ=F", "Nasdaq-100 futures"), ("YM=F", "Dow futures"), ("RTY=F", "Russell 2000 futures")]
FX_PAIRS = [("EURUSD=X", "EUR/USD"), ("USDJPY=X", "USD/JPY"), ("GBPUSD=X", "GBP/USD"), ("DX-Y.NYB", "US dollar index")]
COMMOD = [("CL=F", "WTI crude"), ("BZ=F", "Brent crude"), ("NG=F", "Natural gas"), ("GC=F", "Gold"), ("SI=F", "Silver"), ("HG=F", "Copper")]
MAX_NEWS_SYMBOLS = 8


def _q(sym: str, name: str, q: dict | None) -> dict:
    d = (q or {}).get("data") or {}
    return {"symbol": sym, "name": name, "last": d.get("last"), "change": d.get("change"), "change_pct": d.get("change_pct"),
            "meta": (q or {}).get("meta"), "error": ((q or {}).get("error") or {}).get("reason")}


async def _section(title: str, coro) -> dict:
    try:
        body = await coro
        return {"title": title, **body}
    except DataUnavailable as e:
        return {"title": title, "items": [], "error": e.reason}
    except Exception as e:       # one failing section must not stop the brief
        log.exception("brief section %s failed", title)
        return {"title": title, "items": [], "error": f"{type(e).__name__}: {e}"[:200]}


async def my_symbols() -> tuple[list[str], list[str]]:
    db = get_db()
    held = sorted({r["symbol"] for r in await db.fetchall("SELECT DISTINCT symbol FROM positions")})
    wl = sorted({r["symbol"] for r in await db.fetchall("SELECT DISTINCT symbol FROM watchlist_items")} - set(held))
    return held, wl


async def s_global() -> dict:
    from .monitors import world
    from .quotes import batch_quotes
    w, fut = await asyncio.gather(world(), batch_quotes([s for s, _ in FUTURES]))
    items = []
    for region, rows in w["regions"].items():
        for r in rows:
            d = r.get("data") or {}
            items.append({"group": region, "symbol": r["symbol"], "name": r["name"], "last": d.get("last"), "change_pct": d.get("change_pct"),
                          "market_open": r.get("market_open"), "meta": r.get("meta"), "error": (r.get("error") or {}).get("reason")})
    for s, n in FUTURES:
        items.append({"group": "US futures", **_q(s, n, fut.get(s))})
    return {"items": items}


async def s_rates() -> dict:
    from .monitors import curve
    c = await curve()
    lat, prev = c["latest"], c.get("previous")
    items = []
    for t in ("3 Mo", "2 Yr", "5 Yr", "10 Yr", "30 Yr"):
        v = lat["yields"].get(t)
        p = (prev or {}).get("yields", {}).get(t) if prev else None
        items.append({"name": f"{t} Treasury", "last": v, "change_bp": (v - p) * 100 if v is not None and p is not None else None,
                      "date": lat["date"], "prev_date": (prev or {}).get("date")})
    sp = c["spread_2s10s"]
    if sp:
        items.append({"name": "2s10s spread", "last": sp[-1]["value"], "change_bp": (sp[-1]["value"] - sp[-2]["value"]) * 100 if len(sp) > 1 else None,
                      "date": sp[-1]["date"], "unit": "pp", "computed": "10Y − 2Y"})
    return {"items": items, "meta": c["meta"]}


async def s_fx_cmdty() -> dict:
    from .quotes import batch_quotes
    q = await batch_quotes([s for s, _ in FX_PAIRS + COMMOD])
    return {"items": [{"group": "FX", **_q(s, n, q.get(s))} for s, n in FX_PAIRS] + [{"group": "Commodities (front-month futures)", **_q(s, n, q.get(s))} for s, n in COMMOD]}


async def s_mine(held: list[str], wl: list[str]) -> dict:
    from .quotes import batch_quotes, extended
    syms = held + wl
    if not syms:
        return {"items": [], "note": "No holdings (PORT) or watchlist symbols yet."}
    q, ext = await asyncio.gather(batch_quotes(syms), extended(syms))
    items = []
    for s in syms:
        d = (q.get(s) or {}).get("data") or {}
        e = (ext.get(s) or {}).get("data") or {}
        prev = d.get("prev_close") or e.get("prev_close")
        pre = e.get("pre_price")
        items.append({"symbol": s, "group": "holding" if s in held else "watchlist", "last": d.get("last"), "change_pct": d.get("change_pct"),
                      "pre_price": pre, "pre_time": e.get("pre_time"),
                      "pre_change_pct": (pre / prev - 1) * 100 if pre and prev else None,
                      "meta": (q.get(s) or {}).get("meta"), "error": ((q.get(s) or {}).get("error") or {}).get("reason")})
    movers = sorted([i for i in items if i["change_pct"] is not None or i["pre_change_pct"] is not None],
                    key=lambda i: -abs(i["pre_change_pct"] if i["pre_change_pct"] is not None else i["change_pct"]))[:5]
    return {"items": items, "movers": [m["symbol"] for m in movers],
            "note": "Pre-market change = pre-market price ÷ previous close − 1 (computed; Yahoo pre-market quotes)."}


async def s_earnings(held: list[str], wl: list[str]) -> dict:
    from .monitors import earnings_calendar
    mine = set(held) | set(wl)
    if not mine:
        return {"items": [], "note": "No holdings or watchlist symbols yet."}
    cal = await earnings_calendar("this")
    today = date.today().isoformat()
    rows = [r for r in cal["rows"] if r["symbol"] in mine and (r["date"] or "") >= today]
    return {"items": [{**r, "today": r["date"] == today, "group": "holding" if r["symbol"] in held else "watchlist"} for r in rows], "meta": cal["meta"]}


async def s_eco() -> dict:
    from .monitors import eco_calendar
    c = await eco_calendar(0, 1)
    today = date.today().isoformat()
    return {"items": [r for r in c["rows"] if r["date"] == today], "meta": c["meta"],
            "note": "FRED publishes release dates, not times of day."}


async def s_news(held: list[str]) -> dict:
    from .news import news
    if not held:
        return {"items": [], "note": "No holdings yet."}
    since = datetime.fromtimestamp(time.time() - 36 * 3600).astimezone(NY)
    res = await asyncio.gather(*(news(s) for s in held[:MAX_NEWS_SYMBOLS]), return_exceptions=True)
    items, errors = [], {}
    for s, r in zip(held, res):
        if isinstance(r, Exception):
            errors[s] = getattr(r, "reason", str(r))
            continue
        for it in r["items"][:3]:
            t = it.get("time")
            if t and datetime.fromisoformat(t.replace("Z", "+00:00")) >= since:
                items.append({"symbol": s, "headline": it.get("headline"), "source": it.get("source"), "time": it.get("time"),
                              "url": it.get("url")})
    note = f"Latest 36 h, up to 3 headlines for each of your first {MAX_NEWS_SYMBOLS} holdings (Finnhub)." if len(held) > MAX_NEWS_SYMBOLS else "Latest 36 h (Finnhub)."
    return {"items": items, "errors": errors, "note": note}


async def s_insiders(held: list[str]) -> dict:
    from . import inst, insd
    out = {"items": []}
    if not held:
        return {**out, "note": "No holdings yet."}
    f = await insd.feed("P", scope="holdings", days=3)
    for r in f["rows"]:
        out["items"].append({"kind": "insider purchase", "symbol": r["ticker"], "who": r["owner"], "role": r["roles"], "shares": r["shares"],
                             "price": r["price"], "value": r["value"], "date": r["tx_date"], "filed": r["filed"], "source": "SEC Form 4"})
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    for fnd in await inst.tracked():
        try:
            fl = await inst.filings(fnd["cik"])
        except DataUnavailable:
            continue
        if not any(x["filed"] >= week_ago and x["form"].startswith("13F-HR") for x in fl):
            continue
        try:
            v = await inst.fund(fnd["cik"], map_now=False)
        except DataUnavailable:
            continue
        for r in v["rows"]:
            if r.get("ticker") in held and r["change"] not in (None, "UNCHANGED"):
                out["items"].append({"kind": "13F change", "symbol": r["ticker"], "who": v["name"], "change": r["change"], "shares": r["shares"],
                                     "share_change": r["share_change"], "period": v["period"], "filed": v["filed"], "source": "SEC 13F"})
    out["note"] = "Insider purchases (code P) filed in the last 3 days; 13F changes from tracked funds that filed in the last 7 days."
    return out


async def s_alerts(since: float) -> dict:
    from .alerting import events
    ev = await events(100, since=since)
    return {"items": [{"title": e["title"], "message": e["message"], "at": datetime.fromtimestamp(e["at"]).astimezone(NY).isoformat()} for e in ev]}


async def generate(trigger: str = "manual", now: datetime | None = None) -> dict:
    now = now or utcnow()
    day = now.astimezone(NY).date().isoformat()
    held, wl = await my_symbols()
    prev = await get_db().fetchone("SELECT generated_at FROM briefs WHERE day<? ORDER BY day DESC LIMIT 1", (day,))
    since = prev["generated_at"] if prev else now.timestamp() - 86400
    secs = await asyncio.gather(
        _section("Global markets & US futures", s_global()),
        _section("Treasury yields & 2s10s", s_rates()),
        _section("FX & commodities", s_fx_cmdty()),
        _section("My portfolio & watchlist", s_mine(held, wl)),
        _section("Earnings this week (holdings & watchlists)", s_earnings(held, wl)),
        _section("Economic releases today", s_eco()),
        _section("Top news for my holdings", s_news(held)),
        _section("Insider buys & 13F changes in my holdings", s_insiders(held)),
        _section("Alerts since the last brief", s_alerts(since)),
    )
    content = {"day": day, "generated_at": iso(now), "trigger": trigger, "holdings": held, "watchlist": wl, "sections": list(secs),
               "disclaimer": "Facts and data only, each with its source and time. No commentary, opinions or predictions."}
    await get_db().execute("INSERT INTO briefs(day, generated_at, trigger, content) VALUES(?,?,?,?) "
                           "ON CONFLICT(day) DO UPDATE SET generated_at=excluded.generated_at, trigger=excluded.trigger, content=excluded.content",
                           (day, now.timestamp(), trigger, json.dumps(content, default=str)))
    return content


async def get_brief(day: str) -> dict | None:
    r = await get_db().fetchone("SELECT content FROM briefs WHERE day=?", (day,))
    return json.loads(r["content"]) if r else None


async def list_briefs() -> list[dict]:
    return await get_db().fetchall("SELECT day, generated_at, trigger FROM briefs ORDER BY day DESC LIMIT 400")


async def get_config() -> dict:
    return {"enabled": True, "time": "08:30", **(await get_db().kv_get("brief:config", {}) or {})}


async def set_config(enabled: bool, at: str) -> dict:
    try:
        datetime.strptime(at, "%H:%M")
    except ValueError:
        raise ValueError("time must be HH:MM (24-hour, New York time)")
    await get_db().kv_set("brief:config", {"enabled": bool(enabled), "time": at})
    return await get_config()


def due(now: datetime, cfg: dict, have_today: bool) -> bool:
    local = now.astimezone(NY)
    if not cfg["enabled"] or have_today or local.weekday() >= 5:
        return False
    h, m = map(int, cfg["time"].split(":"))
    return (local.hour, local.minute) >= (h, m)


class Scheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def tick(self, now: datetime | None = None) -> bool:
        now = now or utcnow()
        day = now.astimezone(NY).date().isoformat()
        cfg = await get_config()
        have = await get_db().fetchone("SELECT 1 FROM briefs WHERE day=? AND trigger='scheduled'", (day,))
        if due(now, cfg, bool(have)):
            await generate("scheduled", now)
            return True
        return False

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("scheduled brief failed")
            await asyncio.sleep(60)


scheduler = Scheduler()


# ------------------------------------------------------------------ print view
def _fmt(v, d=2):
    if v is None:
        return "N/A"
    if isinstance(v, (int, float)):
        return f"{v:,.{d}f}"
    return html.escape(str(v))


def _src(meta) -> str:
    if not meta:
        return ""
    return html.escape(f"{meta.get('source', '')} · {meta.get('freshness', '')} · {meta.get('as_of') or meta.get('fetched_at', '')}")


def render_html(b: dict, app_name: str) -> str:
    e = html.escape
    parts = [f"<!doctype html><html><head><meta charset='utf-8'><title>{e(app_name)} brief {e(b['day'])}</title><style>"
             "body{font:12px/1.45 -apple-system,Segoe UI,Arial,sans-serif;max-width:900px;margin:24px auto;color:#111}"
             "h1{font-size:20px;margin:0}h2{font-size:14px;border-bottom:2px solid #c9822a;margin:18px 0 6px;padding-bottom:2px}"
             "table{border-collapse:collapse;width:100%}td,th{padding:2px 6px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}"
             "td.n{text-align:right;font-variant-numeric:tabular-nums}.m{color:#666;font-size:10px}.na{color:#999}.up{color:#0a7d3b}.dn{color:#b3261e}"
             "@media print{button{display:none}a{color:inherit}}</style></head><body>",
             f"<button onclick='window.print()' style='float:right'>Print / Save as PDF</button>"
             f"<h1>{e(app_name)} — morning brief {e(b['day'])}</h1><div class='m'>Generated {e(b['generated_at'])} ({e(b['trigger'])}). {e(b['disclaimer'])}</div>"]
    for s in b["sections"]:
        parts.append(f"<h2>{e(s['title'])}</h2>")
        if s.get("error"):
            parts.append(f"<div class='na'>N/A — {e(s['error'])}</div>")
            continue
        if s.get("note"):
            parts.append(f"<div class='m'>{e(s['note'])}</div>")
        items = s.get("items") or []
        if not items:
            parts.append("<div class='na'>Nothing to report.</div>")
            continue
        keys = [k for k in items[0].keys() if k not in ("meta", "url", "error")]
        parts.append("<table><tr>" + "".join(f"<th>{e(k.replace('_', ' '))}</th>" for k in keys) + "<th>source / time</th></tr>")
        for it in items:
            cells = []
            for k in keys:
                v = it.get(k)
                cls = " class='n'" if isinstance(v, (int, float)) and not isinstance(v, bool) else ""
                txt = _fmt(v)
                if k == "headline" and it.get("url"):
                    txt = f"<a href='{e(it['url'])}'>{txt}</a>"
                cells.append(f"<td{cls}>{txt}</td>")
            src = _src(it.get("meta") or s.get("meta")) or e(str(it.get("source") or ""))
            err = f" <span class='na'>({e(it['error'])})</span>" if it.get("error") else ""
            parts.append("<tr>" + "".join(cells) + f"<td class='m'>{src}{err}</td></tr>")
        parts.append("</table>")
    parts.append("</body></html>")
    return "".join(parts)
