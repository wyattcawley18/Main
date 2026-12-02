"""ALRT engine: price, technical and event alerts, stored in SQLite with a history of every trigger, delivered
on-screen / browser and optionally by phone push (ntfy.sh) and email (your own SMTP server).

Alerts only run while Atlas Terminal is running. One-shot alerts (price levels, day %) deactivate when they fire;
the others keep watching and record each event once (de-duplicated)."""
from __future__ import annotations

import asyncio
import json
import logging
import smtplib
import ssl
import time
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from ..config import _env
from ..core import http
from ..core.cache import TTL, fetch
from ..core.db import get_db
from ..core.models import DataUnavailable, ProviderError, iso, utcnow
from ..core.ratelimit import DailyQuota
from ..providers.registry import P

log = logging.getLogger("atlas.alerts")
NY = ZoneInfo("America/New_York")

# kind -> (label, needs a ticker, one-shot)
KINDS = {
    "above": ("Price ≥", True, True), "below": ("Price ≤", True, True),
    "pct_up": ("Day change ≥ +%", True, True), "pct_down": ("Day change ≤ −%", True, True),
    "ma_cross": ("Crosses moving average", True, False), "volume_spike": ("Volume ≥ N × 3-month average", True, False),
    "high_52w": ("New 52-week high", True, False), "low_52w": ("New 52-week low", True, False),
    "earnings_soon": ("Earnings within N days (my holdings)", False, False),
    "insider_buy": ("Insider purchase ≥ $ (my holdings)", False, False),
    "filing_13f": ("New 13F filing from a fund", False, False),
    "fred_release": ("New FRED data release", False, False),
    "paper_fill": ("Paper order filled (SIMULATED)", False, False),
}
ALERT_KINDS = {k: v[0] for k, v in KINDS.items()}
NTFY_QUOTA = DailyQuota("ntfy.sh", 200)          # free tier: 250 messages/day
EMAIL_QUOTA = DailyQuota("SMTP", 100)


# ================================================================== delivery
def delivery_config() -> dict:
    return {"ntfy": bool(_env("NTFY_TOPIC")), "ntfy_server": _env("NTFY_SERVER", "https://ntfy.sh"),
            "email": bool(_env("SMTP_HOST") and _env("ALERT_EMAIL_TO")), "email_to_set": bool(_env("ALERT_EMAIL_TO"))}


async def send_ntfy(title: str, message: str, tags: str = "chart_with_upwards_trend") -> str:
    topic = _env("NTFY_TOPIC")
    if not topic:
        return "skipped: NTFY_TOPIC not set in .env"
    try:
        await NTFY_QUOTA.consume()
    except ProviderError as e:
        return f"failed: {e.reason}"
    server = _env("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    try:
        r = await http.client().post(f"{server}/{topic}", content=message.encode(), timeout=15,
                                     headers={"Title": title.encode("ascii", "replace").decode(), "Tags": tags, "Priority": "default"})
    except Exception as e:
        return f"failed: network error ({type(e).__name__})"
    if r.status_code == 429:
        return "failed: ntfy.sh rate-limited this network (HTTP 429) — try again later"
    return "sent" if r.status_code < 300 else f"failed: ntfy HTTP {r.status_code}"


def _send_email_sync(subject: str, body: str) -> str:
    host, port = _env("SMTP_HOST"), int(_env("SMTP_PORT", "587") or 587)
    user, pw = _env("SMTP_USER"), _env("SMTP_PASSWORD")
    to = _env("ALERT_EMAIL_TO")
    sender = _env("SMTP_FROM") or user or to
    if not host or not to:
        return "skipped: SMTP_HOST / ALERT_EMAIL_TO not set in .env"
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to
    msg.set_content(body)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context()) as s:
                if user:
                    s.login(user, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                if user:
                    s.login(user, pw)
                s.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        return "failed: SMTP login rejected (check SMTP_USER / SMTP_PASSWORD — use an app password)"
    except Exception as e:      # never include credentials in the message
        return f"failed: {type(e).__name__}"
    return "sent"


async def send_email(subject: str, body: str) -> str:
    if not (_env("SMTP_HOST") and _env("ALERT_EMAIL_TO")):
        return "skipped: SMTP_HOST / ALERT_EMAIL_TO not set in .env"
    try:
        await EMAIL_QUOTA.consume()
    except ProviderError as e:
        return f"failed: {e.reason}"
    return await asyncio.to_thread(_send_email_sync, subject, body)


# ================================================================== engine
def _params(a: dict) -> dict:
    try:
        return json.loads(a.get("params") or "{}") or {}
    except ValueError:
        return {}


def _channels(a: dict) -> dict:
    try:
        c = json.loads(a.get("channels") or "{}") or {}
    except ValueError:
        c = {}
    return {"screen": True, "ntfy": bool(c.get("ntfy")), "email": bool(c.get("email"))}


def ma_cross_hit(prev_close: float, last: float, ma: float, direction: str) -> str | None:
    """'up' when price moves from below to at/above the MA, 'down' for the reverse (direction: above|below|any)."""
    if prev_close < ma <= last and direction in ("above", "any"):
        return "up"
    if prev_close > ma >= last and direction in ("below", "any"):
        return "down"
    return None


class AlertEngine:
    """Evaluated on every quote poll by the live hub, plus a slower loop for event alerts."""

    def __init__(self) -> None:
        self.active: list[dict] = []
        self.broadcast = None
        self._refs: dict[str, tuple[str, dict]] = {}
        self._task: asyncio.Task | None = None
        self._last: dict[str, float] = {}

    async def reload(self) -> None:
        self.active = await get_db().fetchall("SELECT * FROM alerts WHERE active=1")

    def symbols(self) -> set[str]:
        return {a["symbol"] for a in self.active if KINDS.get(a["kind"], ("", False))[1]}

    # ---------------------------------------------------------------- recording & delivery
    async def fire(self, a: dict, title: str, message: str, data: dict | None = None, dedupe: str | None = None,
                   price: float | None = None, change_pct: float | None = None, meta: dict | None = None) -> bool:
        db = get_db()
        key = dedupe or f"{a['id']}:{time.time()}"
        try:
            eid = await db.execute("INSERT INTO alert_events(alert_id, kind, symbol, title, message, data, dedupe_key) VALUES(?,?,?,?,?,?,?)",
                                   (a["id"], a["kind"], a["symbol"], title, message, json.dumps(data or {}), key))
        except Exception:      # UNIQUE(dedupe_key): already recorded
            return False
        ch = _channels(a)
        delivery = {"screen": "sent" if self.broadcast else "no browser connected"}
        if self.broadcast:
            try:
                await self.broadcast({"type": "alert", "alert": {**{k: a[k] for k in ("id", "symbol", "kind", "value", "note")},
                                                                  "label": title, "message": message, "triggered_price": price,
                                                                  "change_pct": change_pct, "meta": meta, "triggered_at": iso(utcnow())}})
            except Exception:
                delivery["screen"] = "failed"
        if ch["ntfy"]:
            delivery["ntfy"] = await send_ntfy(title, message)
        if ch["email"]:
            delivery["email"] = await send_email(f"Atlas alert: {title}", message)
        await db.execute("UPDATE alert_events SET delivery=? WHERE id=?", (json.dumps(delivery), eid))
        log.info("alert %s fired: %s", a["id"], title)
        return True

    # ---------------------------------------------------------------- live (every quote poll)
    async def _refs_for(self, symbol: str) -> dict | None:
        """Prior-session references from daily history (cached per day): 50/200-day MA, 52-week high/low excluding today."""
        today = date.today().isoformat()
        hit = self._refs.get(symbol)
        if hit and hit[0] == today:
            return hit[1]
        from .history import get_history
        try:
            h = await get_history(symbol, "1Y")
            h5 = await get_history(symbol, "5Y")
        except DataUnavailable:
            return None
        bars = [b for b in h.data["bars"] if (b.get("d") or "") < today]
        closes = [b["c"] for b in h5.data["bars"] if (b.get("d") or "") < today and b.get("c") is not None]
        if len(bars) < 20 or len(closes) < 50:
            return None
        ref = {"prev_close": closes[-1], "ma50": sum(closes[-50:]) / 50, "ma200": sum(closes[-200:]) / 200 if len(closes) >= 200 else None,
               "high_52w": max(b["h"] for b in bars[-252:] if b.get("h") is not None),
               "low_52w": min(b["l"] for b in bars[-252:] if b.get("l") is not None), "as_of": bars[-1].get("d"), "source": h.meta.source}
        self._refs[symbol] = (today, ref)
        return ref

    async def __call__(self, quotes: dict[str, dict]) -> None:
        fired_once = False
        day = date.today().isoformat()
        for a in list(self.active):
            kind = a["kind"]
            q = (quotes.get(a["symbol"]) or {}).get("data") or {}
            meta = (quotes.get(a["symbol"]) or {}).get("meta")
            last, pct = q.get("last"), q.get("change_pct")
            if kind in ("above", "below", "pct_up", "pct_down"):
                hit = ((kind == "above" and last is not None and last >= a["value"]) or
                       (kind == "below" and last is not None and last <= a["value"]) or
                       (kind == "pct_up" and pct is not None and pct >= a["value"]) or
                       (kind == "pct_down" and pct is not None and pct <= -abs(a["value"])))
                if hit:
                    await get_db().execute("UPDATE alerts SET active=0, triggered_at=unixepoch(), triggered_price=? WHERE id=?", (last, a["id"]))
                    await self.fire(a, f"{a['symbol']} {ALERT_KINDS[kind]} {a['value']:g}",
                                    f"{a['symbol']} last {last} ({pct:+.2f}% today)" if pct is not None else f"{a['symbol']} last {last}",
                                    {"last": last, "change_pct": pct}, price=last, change_pct=pct, meta=meta)
                    fired_once = True
            elif kind in ("ma_cross", "high_52w", "low_52w") and last is not None:
                ref = await self._refs_for(a["symbol"])
                if not ref:
                    continue
                p = _params(a)
                if kind == "ma_cross":
                    n = int(p.get("ma", 200))
                    ma = ref["ma200"] if n == 200 else ref["ma50"]
                    if ma is None:
                        continue
                    side = ma_cross_hit(ref["prev_close"], last, ma, p.get("direction", "any"))
                    if side:
                        await self.fire(a, f"{a['symbol']} crossed {'above' if side == 'up' else 'below'} its {n}-day MA",
                                        f"{a['symbol']} {last} vs {n}-day MA {ma:.2f} (previous close {ref['prev_close']}, as of {ref['as_of']})",
                                        {"last": last, "ma": ma, "n": n, "prev_close": ref["prev_close"]}, dedupe=f"{a['id']}:{day}:{side}",
                                        price=last, change_pct=pct, meta=meta)
                elif kind == "high_52w" and last > ref["high_52w"]:
                    await self.fire(a, f"{a['symbol']} new 52-week high", f"{a['symbol']} {last} > prior 52-week high {ref['high_52w']} (through {ref['as_of']})",
                                    {"last": last, "prior": ref["high_52w"]}, dedupe=f"{a['id']}:{day}", price=last, change_pct=pct, meta=meta)
                elif kind == "low_52w" and last < ref["low_52w"]:
                    await self.fire(a, f"{a['symbol']} new 52-week low", f"{a['symbol']} {last} < prior 52-week low {ref['low_52w']} (through {ref['as_of']})",
                                    {"last": last, "prior": ref["low_52w"]}, dedupe=f"{a['id']}:{day}", price=last, change_pct=pct, meta=meta)
        if fired_once:
            await self.reload()

    # ---------------------------------------------------------------- slow loop (event alerts)
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.check_events()
            except Exception:
                log.exception("event alerts check failed")
            await asyncio.sleep(60)

    def _due(self, key: str, every: float) -> bool:
        if time.time() - self._last.get(key, 0) >= every:
            self._last[key] = time.time()
            return True
        return False

    async def check_events(self, force: bool = False) -> None:
        kinds: dict[str, list[dict]] = {}
        for a in self.active:
            kinds.setdefault(a["kind"], []).append(a)
        if kinds.get("volume_spike") and (force or self._due("volume", 120)):
            await self._check_volume(kinds["volume_spike"])
        if kinds.get("earnings_soon") and (force or self._due("earn", 6 * 3600)):
            await self._check_earnings(kinds["earnings_soon"])
        if kinds.get("filing_13f") and (force or self._due("13f", 6 * 3600)):
            await self._check_13f(kinds["filing_13f"])
        if kinds.get("fred_release") and (force or self._due("fred", 2 * 3600)):
            await self._check_fred(kinds["fred_release"])

    async def _check_volume(self, alerts: list[dict]) -> None:
        syms = sorted({a["symbol"] for a in alerts})
        try:
            res = await P.yahoo.quotes(syms)
        except ProviderError:
            return
        day = date.today().isoformat()
        for a in alerts:
            s = res.get(a["symbol"])
            if not s:
                continue
            d = s.data
            vol, avg = d.get("volume"), d.get("avg_volume_3m")
            n = float(_params(a).get("multiple", a["value"] or 2))
            if vol and avg and vol >= n * avg:
                await self.fire(a, f"{a['symbol']} volume {vol / avg:.1f}× its 3-month average",
                                f"{a['symbol']} volume {vol:,.0f} vs 3-month average {avg:,.0f} (threshold {n:g}×) · Yahoo",
                                {"volume": vol, "avg_3m": avg}, dedupe=f"{a['id']}:{day}", price=d.get("last"), change_pct=d.get("change_pct"),
                                meta=s.meta.to_dict())

    async def _check_earnings(self, alerts: list[dict]) -> None:
        from .insd import my_symbols
        held = await my_symbols("holdings")
        if not held:
            return
        days = max(int(_params(a).get("days", a["value"] or 7)) for a in alerts)
        start, end = date.today().isoformat(), (date.today() + timedelta(days=days)).isoformat()
        try:
            cal = await fetch(f"fh:cal:{start}:{end}", TTL["calendar"], [("Finnhub", lambda: P.finnhub.earnings_calendar(start, end))], "earnings calendar")
        except DataUnavailable:
            return
        for a in alerts:
            n = int(_params(a).get("days", a["value"] or 7))
            lim = (date.today() + timedelta(days=n)).isoformat()
            for r in cal.data:
                if r.get("symbol") in held and r.get("date") and r["date"] <= lim:
                    when = {"bmo": "before open", "amc": "after close"}.get((r.get("hour") or "").lower(), "time not announced")
                    await self.fire(a, f"{r['symbol']} reports earnings {r['date']}",
                                    f"{r['symbol']} earnings on {r['date']} ({when}); EPS estimate {r.get('epsEstimate')} · Finnhub",
                                    r, dedupe=f"{a['id']}:{r['symbol']}:{r['date']}")

    async def _check_13f(self, alerts: list[dict]) -> None:
        from . import inst
        for a in alerts:
            cik = int(_params(a).get("cik") or 0)
            if not cik:
                continue
            try:
                fl = await inst.filings(cik)
            except DataUnavailable:
                continue
            seen = set(json.loads(a.get("last_state") or "[]"))
            accs = [f["accession"] for f in fl if f["form"].startswith("13F")]
            if not seen:          # first check: remember what exists, alert only on new ones
                await get_db().execute("UPDATE alerts SET last_state=? WHERE id=?", (json.dumps(accs), a["id"]))
                a["last_state"] = json.dumps(accs)
                continue
            for f in fl:
                if f["form"].startswith("13F") and f["accession"] not in seen:
                    await self.fire(a, f"New {f['form']} from {f.get('entity') or cik}",
                                    f"{f.get('entity') or cik} filed {f['form']} for the quarter ending {f['period']} on {f['filed']} · SEC EDGAR",
                                    f, dedupe=f"{a['id']}:{f['accession']}")
            await get_db().execute("UPDATE alerts SET last_state=? WHERE id=?", (json.dumps(accs), a["id"]))

    async def _check_fred(self, alerts: list[dict]) -> None:
        for a in alerts:
            sid = str(_params(a).get("series") or a["symbol"]).upper()
            start = (date.today() - timedelta(days=800)).isoformat()
            try:
                s = await fetch(f"alert:fred:{sid}", 1800, [("FRED", lambda: P.fred.observations(sid, start)),
                                                            ("FRED", lambda: P.fred.observations_csv(sid, start))], f"FRED {sid}")
            except DataUnavailable:
                continue
            last = s.data[-1]
            state = f"{last['date']}={last['value']}"
            if not a.get("last_state"):
                await get_db().execute("UPDATE alerts SET last_state=? WHERE id=?", (state, a["id"]))
                a["last_state"] = state
                continue
            if state != a["last_state"]:
                prev = s.data[-2] if len(s.data) > 1 else None
                await self.fire(a, f"FRED {sid}: new data for {last['date']}",
                                f"{sid} {last['date']}: {last['value']}" + (f" (prior {prev['date']}: {prev['value']})" if prev else "") + " · FRED",
                                {"last": last, "prev": prev}, dedupe=f"{a['id']}:{state}")
                await get_db().execute("UPDATE alerts SET last_state=? WHERE id=?", (state, a["id"]))
                a["last_state"] = state

    # ---------------------------------------------------------------- hooks
    async def on_paper_fill(self, fill: dict) -> None:
        for a in [x for x in self.active if x["kind"] == "paper_fill"]:
            acct = _params(a).get("account_id")
            if acct and int(acct) != int(fill.get("account_id") or 0):
                continue
            key = f"{a['id']}:{fill.get('combo_id') and 'c' + str(fill['combo_id']) or fill.get('id')}"
            if fill.get("rejected"):
                await self.fire(a, f"Paper order rejected: {fill.get('symbol')}", f"SIMULATED · {fill.get('reason')}", fill, dedupe=key + ":rej")
            elif fill.get("margin_call"):
                await self.fire(a, f"Paper margin call: {fill.get('account')}", f"SIMULATED · equity {fill.get('equity')} below maintenance",
                                fill, dedupe=f"{a['id']}:mc:{date.today()}")
            else:
                await self.fire(a, f"Paper fill: {str(fill.get('side', '')).upper()} {fill.get('qty')} {fill.get('symbol')} @ {fill.get('price')}",
                                f"SIMULATED · {fill.get('account')} · {fill.get('note') or ''}".strip(" ·"), fill, dedupe=key)

    async def on_insider(self, rows: list[dict]) -> None:
        alerts = [x for x in self.active if x["kind"] == "insider_buy"]
        if not alerts:
            return
        from .insd import my_symbols
        mine = await my_symbols("holdings")
        for a in alerts:
            mn = float(_params(a).get("min_value", a["value"] or 0))
            for r in rows:
                if r["code"] == "P" and not r["derivative"] and r["ticker"] in mine and (r["value"] or 0) >= mn:
                    await self.fire(a, f"Insider purchase in {r['ticker']}: ${r['value']:,.0f}",
                                    f"{r['owner']} ({r['roles'] or 'insider'}) bought {r['shares']:,.0f} sh at {r['price']} on {r['tx_date']} · SEC Form 4",
                                    r, dedupe=f"{a['id']}:{r['accession']}:{r['owner']}:{r['tx_date']}:{r['shares']}", price=r["price"])


alert_engine = AlertEngine()


# ================================================================== CRUD
async def list_alerts() -> list[dict]:
    rows = await get_db().fetchall("SELECT * FROM alerts ORDER BY active DESC, COALESCE(triggered_at, created) DESC")
    for r in rows:
        r["params"] = _params(r)
        r["channels"] = _channels(r)
        r["label"] = ALERT_KINDS.get(r["kind"], r["kind"])
        r["one_shot"] = KINDS.get(r["kind"], ("", False, True))[2]
    return rows


async def insert_alert(symbol: str, kind: str, value: float, note: str | None, params: dict | None = None, channels: dict | None = None) -> int:
    aid = await get_db().execute("INSERT INTO alerts(symbol, kind, op, value, note, params, channels) VALUES(?,?,?,?,?,?,?)",
                                 (symbol, kind, ALERT_KINDS[kind], value, (note or "")[:200] or None, json.dumps(params or {}),
                                  json.dumps(channels or {})))
    await alert_engine.reload()
    return aid


async def update_channels(aid: int, channels: dict) -> None:
    await get_db().execute("UPDATE alerts SET channels=? WHERE id=?", (json.dumps({"ntfy": bool(channels.get("ntfy")), "email": bool(channels.get("email"))}), aid))
    await alert_engine.reload()


async def delete_alert(aid: int) -> None:
    await get_db().execute("DELETE FROM alerts WHERE id=?", (aid,))
    await alert_engine.reload()


async def rearm_alert(aid: int) -> None:
    await get_db().execute("UPDATE alerts SET active=1, triggered_at=NULL, triggered_price=NULL WHERE id=?", (aid,))
    await alert_engine.reload()


async def set_active(aid: int, active: bool) -> None:
    await get_db().execute("UPDATE alerts SET active=? WHERE id=?", (1 if active else 0, aid))
    await alert_engine.reload()


async def events(limit: int = 300, since: float | None = None) -> list[dict]:
    if since is not None:
        rows = await get_db().fetchall("SELECT * FROM alert_events WHERE at>=? ORDER BY at DESC, id DESC LIMIT ?", (since, limit))
    else:
        rows = await get_db().fetchall("SELECT * FROM alert_events ORDER BY at DESC, id DESC LIMIT ?", (limit,))
    for r in rows:
        r["data"] = json.loads(r["data"] or "{}")
        r["delivery"] = json.loads(r["delivery"] or "{}")
    return rows


async def test_delivery(channel: str) -> str:
    msg = "Test message from Atlas Terminal — alert delivery works."
    if channel == "ntfy":
        return await send_ntfy("Atlas Terminal test", msg)
    if channel == "email":
        return await send_email("Atlas Terminal test", msg)
    raise ValueError("channel must be ntfy or email")
