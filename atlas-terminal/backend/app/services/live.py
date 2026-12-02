"""Live quote hub. Browser clients subscribe to symbols over /ws; the hub
  1) streams trades from the Finnhub WebSocket (REAL-TIME, up to 50 symbols on free), and
  2) polls quotes every few seconds (Finnhub within a small per-loop budget, the rest via one Yahoo batch),
then pushes only changed quotes. Alert checks hook in here too."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from fastapi import WebSocket

from ..config import settings
from ..core.markets import market_meta
from .quotes import batch_quotes

log = logging.getLogger("atlas.live")

POLL_SECONDS = 5
FINNHUB_PER_LOOP = 2
WS_MAX_SYMBOLS = 50


def ws_eligible(sym: str) -> bool:
    """Finnhub's free WebSocket streams US stocks only: no indices (^), FX/futures (=), crypto (-USD)
    or exchange-suffixed listings (FTSEMIB.MI, VOD.L). US share classes like BRK.B are kept."""
    if sym.startswith("^") or "=" in sym or sym.endswith("-USD"):
        return False
    base, dot, suffix = sym.partition(".")
    return not dot or suffix in {"A", "B", "C", "K"}       # share classes; .L/.T/.V/.MI/.TO… are other exchanges


class Hub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, set[str]] = {}
        self.last_sent: dict[str, tuple] = {}
        self._task: asyncio.Task | None = None
        self._ws_task: asyncio.Task | None = None
        self.finnhub_ws_state = "off"
        self._ws_subscribed: set[str] = set()
        self._ws_conn = None
        self.listeners: list = []   # async callables(symbol, quote_dict) e.g. alert engine

    # -------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._poll_loop())
        key = settings.finnhub_key
        if key and key != "proxy-injected" and self._ws_task is None:
            self._ws_task = asyncio.create_task(self._finnhub_ws_loop(key))

    async def stop(self) -> None:
        for t in (self._task, self._ws_task):
            if t:
                t.cancel()
        self._task = self._ws_task = None

    def symbols(self) -> set[str]:
        out: set[str] = set()
        for subs in self.clients.values():
            out |= subs
        return out

    # -------------------------------------------------------------- clients
    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients[ws] = set()
        await ws.send_json({"type": "hello", "finnhub_ws": self.finnhub_ws_state, "poll_seconds": POLL_SECONDS})

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)

    async def handle(self, ws: WebSocket, msg: dict) -> None:
        op = msg.get("op")
        syms = {str(s).upper() for s in msg.get("symbols") or [] if s}
        if op == "sub":
            self.clients[ws] |= syms
            await self._push_snapshot(ws, syms)
            await self._sync_ws_subscriptions()
        elif op == "unsub":
            self.clients[ws] -= syms
            await self._sync_ws_subscriptions()
        elif op == "set":
            self.clients[ws] = syms
            await self._push_snapshot(ws, syms)
            await self._sync_ws_subscriptions()
        elif op == "ping":
            await ws.send_json({"type": "pong", "t": time.time()})

    async def _push_snapshot(self, ws: WebSocket, syms: set[str]) -> None:
        if not syms:
            return
        quotes = await batch_quotes(sorted(syms), finnhub_budget=FINNHUB_PER_LOOP)
        await self._send(ws, {"type": "quotes", "quotes": quotes})

    async def _send(self, ws: WebSocket, payload: dict) -> None:
        try:
            await ws.send_text(json.dumps(payload, default=str))
        except Exception:
            self.disconnect(ws)

    async def broadcast_all(self, payload: dict) -> None:
        for ws in list(self.clients):
            await self._send(ws, payload)

    async def broadcast_quotes(self, quotes: dict[str, dict]) -> None:
        for ws, subs in list(self.clients.items()):
            mine = {s: q for s, q in quotes.items() if s in subs}
            if mine:
                await self._send(ws, {"type": "quotes", "quotes": mine})

    # -------------------------------------------------------------- polling
    async def _poll_loop(self) -> None:
        rr = 0
        while True:
            try:
                await asyncio.sleep(POLL_SECONDS)
                syms = sorted(self.symbols() | self._listener_symbols())
                if not syms:
                    continue
                rr = (rr + FINNHUB_PER_LOOP) % max(1, len(syms))
                ordered = syms[rr:] + syms[:rr]
                quotes = await batch_quotes(ordered, finnhub_budget=FINNHUB_PER_LOOP)
                changed = {}
                for s, q in quotes.items():
                    d = q.get("data") or {}
                    sig = (d.get("last"), d.get("change"), (q.get("meta") or {}).get("as_of"))
                    if self.last_sent.get(s) != sig:
                        self.last_sent[s] = sig
                        changed[s] = q
                if changed:
                    await self.broadcast_quotes(changed)
                for fn in self.listeners:
                    try:
                        await fn(quotes)
                    except Exception:
                        log.exception("quote listener failed")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("poll loop error")

    def _listener_symbols(self) -> set[str]:
        out: set[str] = set()
        for fn in self.listeners:
            getter = getattr(fn, "symbols", None)
            if getter:
                out |= set(getter())
        return out

    # -------------------------------------------------------------- Finnhub WebSocket
    async def _sync_ws_subscriptions(self) -> None:
        conn = self._ws_conn
        if conn is None:
            return
        want = {s for s in self.symbols() if ws_eligible(s)}
        want = set(sorted(want)[:WS_MAX_SYMBOLS])
        try:
            for s in want - self._ws_subscribed:
                await conn.send(json.dumps({"type": "subscribe", "symbol": s}))
            for s in self._ws_subscribed - want:
                await conn.send(json.dumps({"type": "unsubscribe", "symbol": s}))
            self._ws_subscribed = want
        except Exception:
            log.warning("finnhub ws subscription update failed")

    async def _finnhub_ws_loop(self, key: str) -> None:
        import websockets
        backoff = 2
        while True:
            try:
                self.finnhub_ws_state = "connecting"
                async with websockets.connect(f"wss://ws.finnhub.io?token={key}", ping_interval=20,
                                              open_timeout=10) as conn:
                    self._ws_conn = conn
                    self._ws_subscribed = set()
                    self.finnhub_ws_state = "connected"
                    backoff = 2
                    await self._sync_ws_subscriptions()
                    async for raw in conn:
                        msg = json.loads(raw)
                        if msg.get("type") == "trade":
                            await self._on_trades(msg.get("data") or [])
                        elif msg.get("type") == "error":
                            log.warning("finnhub ws error: %s", msg.get("msg"))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.finnhub_ws_state = f"down ({type(e).__name__})"
                log.info("finnhub ws disconnected: %s", e)
            finally:
                self._ws_conn = None
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 120)

    async def _on_trades(self, trades: list[dict]) -> None:
        latest: dict[str, dict] = {}
        for t in trades:
            s = t.get("s")
            if s and (s not in latest or t.get("t", 0) >= latest[s].get("t", 0)):
                latest[s] = t
        for s, t in latest.items():
            ts = datetime.fromtimestamp(t["t"] / 1000, tz=timezone.utc)
            meta = market_meta("Finnhub WebSocket", ts, s).to_dict()
            payload = {"type": "trade", "symbol": s, "price": t.get("p"), "size": t.get("v"), "meta": meta}
            for ws, subs in list(self.clients.items()):
                if s in subs:
                    await self._send(ws, payload)


hub = Hub()
