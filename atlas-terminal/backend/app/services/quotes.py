"""Quotes: Finnhub primary, Yahoo fallback/gap-fill. Batch path spends Finnhub budget without blocking
and pushes anything rate-limited or uncovered to a single Yahoo batch call."""
from __future__ import annotations

import asyncio

from ..core.cache import TTL, cache, fetch
from ..core.models import DataUnavailable, ProviderError, Sourced, field_value
from ..core import health
from ..providers.registry import P


async def get_quote(symbol: str) -> Sourced:
    return await fetch(f"quote:{symbol}", TTL["quote"], [
        ("Finnhub", lambda: P.finnhub.quote(symbol)),
        ("Yahoo (yfinance)", lambda: P.yahoo.quote(symbol)),
    ], f"quote {symbol}", swr=60)


async def batch_quotes(symbols: list[str], finnhub_budget: int = 25) -> dict[str, dict]:
    """Return sym -> {"data","meta"} or {"error": {...}}. Never blocks waiting on a rate limiter."""
    out: dict[str, dict] = {}
    need: list[str] = []
    for s in dict.fromkeys(symbols):
        hit = await cache.get(f"quote:{s}")
        if hit and hit[1]:
            out[s] = Sourced(hit[0].data, hit[0].meta.with_(cached=True)).to_dict()
        else:
            need.append(s)

    attempts: dict[str, list[dict]] = {s: [] for s in need}
    yahoo_needed: list[str] = []
    finn = [s for s in need if not (s.startswith("^") or "=" in s or s.endswith("-USD"))][:finnhub_budget]
    others = [s for s in need if s not in finn]
    yahoo_needed.extend(others)

    async def one(s: str):
        try:
            v = await P.finnhub.quote(s, max_wait=0)
            health.record_ok(v.meta.source)
            await cache.set(f"quote:{s}", v, TTL["quote"])
            out[s] = v.to_dict()
        except ProviderError as e:
            attempts[s].append(e.as_attempt())
            if e.kind != "missing_key":
                health.record_error(e.provider, e)
            yahoo_needed.append(s)

    if P.finnhub.key:
        await asyncio.gather(*(one(s) for s in finn))
    else:
        for s in finn:
            attempts[s].append({"provider": "Finnhub", "kind": "missing_key", "reason": "FINNHUB_API_KEY not set"})
        yahoo_needed.extend(finn)

    if yahoo_needed:
        try:
            got = await P.yahoo.quotes(yahoo_needed)
            health.record_ok(P.yahoo.name)
        except ProviderError as e:
            health.record_error(e.provider, e)
            got = {}
            for s in yahoo_needed:
                attempts[s].append(e.as_attempt())
        for s in yahoo_needed:
            if s in got:
                await cache.set(f"quote:{s}", got[s], TTL["quote"])
                out[s] = got[s].to_dict()
            else:
                if not any(a["provider"] == P.yahoo.name for a in attempts[s]):
                    attempts[s].append({"provider": P.yahoo.name, "kind": "not_found", "reason": f"no quote for {s}"})
                stale = await cache.get(f"quote:{s}", allow_stale=True)
                if stale:
                    out[s] = Sourced(stale[0].data, stale[0].meta.with_(stale=True, cached=True)).to_dict()
                else:
                    err = DataUnavailable(f"quote {s}", attempts[s])
                    out[s] = {"error": {"reason": err.reason, "attempts": err.attempts, "status": err.status}}
    return out


async def extended(symbols: list[str]) -> dict[str, dict]:
    """Yahoo-only fields (volume, bid/ask, 52w, market cap, averages) for many symbols in one call."""
    out: dict[str, dict] = {}
    need = []
    for s in symbols:
        hit = await cache.get(f"yq:{s}")
        if hit and hit[1]:
            out[s] = Sourced(hit[0].data, hit[0].meta.with_(cached=True)).to_dict()
        else:
            need.append(s)
    if need:
        try:
            got = await P.yahoo.quotes(need)
            health.record_ok(P.yahoo.name)
        except ProviderError as e:
            health.record_error(e.provider, e)
            got = {}
        for s, v in got.items():
            await cache.set(f"yq:{s}", v, 30)
            out[s] = v.to_dict()
    return out


async def quote_detail(symbol: str) -> dict:
    """Q function: primary quote + Yahoo extras (bid/ask, volume, averages) + locally computed VWAP.
    Each field carries its own source."""
    primary_t = asyncio.create_task(_safe(get_quote(symbol)))
    extras_t = asyncio.create_task(_safe(fetch(f"yq:{symbol}", 30, [
        ("Yahoo (yfinance)", lambda: P.yahoo.quote(symbol))], f"quote extras {symbol}", swr=120)))
    vwap_t = asyncio.create_task(_safe(fetch(f"vwap:{symbol}", 60, [
        ("Yahoo (yfinance)", lambda: P.yahoo.intraday_vwap(symbol))], f"VWAP {symbol}", swr=240)))
    primary, extras, vwap = await primary_t, await extras_t, await vwap_t

    if isinstance(primary, DataUnavailable) and isinstance(extras, DataUnavailable):
        raise primary

    p = primary if isinstance(primary, Sourced) else extras
    x = extras if isinstance(extras, Sourced) else None

    def pf(k):  # primary field, falling back to Yahoo extras
        if isinstance(p, Sourced) and p.data.get(k) is not None:
            return field_value(p.data[k], p.meta)
        if x and x.data.get(k) is not None:
            return field_value(x.data[k], x.meta)
        return field_value(None, None, "not provided by quote sources")

    def xf(k, reason="Yahoo did not report this field"):
        if x and x.data.get(k) is not None:
            return field_value(x.data[k], x.meta)
        return field_value(None, None, extras.reason if isinstance(extras, DataUnavailable) else reason)

    fields = {k: pf(k) for k in ("last", "change", "change_pct", "open", "high", "low", "prev_close")}
    for k in ("bid", "ask", "bid_size", "ask_size", "volume", "avg_volume_3m", "avg_volume_10d",
              "high_52w", "low_52w", "market_cap"):
        fields[k] = xf(k, "bid/ask not available (market closed or not reported)" if k in ("bid", "ask", "bid_size", "ask_size") else "Yahoo did not report this field")
    vol, avg = fields["volume"].get("v"), fields["avg_volume_3m"].get("v")
    if vol is not None and avg:
        fields["vol_vs_avg"] = {**field_value(vol / avg, x.meta), "note": "computed: volume / 3-month average volume"}
    else:
        fields["vol_vs_avg"] = field_value(None, None, "needs both volume and average volume")
    if isinstance(vwap, Sourced):
        fields["vwap"] = {**field_value(vwap.data["vwap"], vwap.meta), "note": vwap.meta.note}
    else:
        fields["vwap"] = field_value(None, None, f"VWAP not computable — {vwap.reason}")
    name = (x.data.get("name") if x else None)
    return {
        "symbol": symbol,
        "name": name,
        "currency": x.data.get("currency") if x else None,
        "exchange": x.data.get("exchange") if x else None,
        "market_state": x.data.get("market_state") if x else None,
        "fields": fields,
        "primary_meta": p.meta.to_dict() if isinstance(p, Sourced) else None,
        "primary_error": primary.reason if isinstance(primary, DataUnavailable) else None,
    }


async def _safe(coro):
    try:
        return await coro
    except DataUnavailable as e:
        return e
