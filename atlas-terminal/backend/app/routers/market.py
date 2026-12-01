from __future__ import annotations

from fastapi import APIRouter, Query

from ..config import APP_NAME, BRAND
from ..core import health
from ..core.markets import all_status
from ..core.models import iso, utcnow
from ..providers.registry import P
from ..services import history, quotes, symbols, tape
from ..services.live import hub
from .common import sym

router = APIRouter(prefix="/api")


@router.get("/meta")
async def meta():
    return {"app_name": APP_NAME, "brand": BRAND, "configured": P.configured(), "server_time": iso(utcnow())}


@router.get("/status")
async def status():
    used = await P.fmp.quota.used()
    return {
        "server_time": iso(utcnow()),
        "markets": all_status(),
        "providers": health.snapshot(),
        "configured": P.configured(),
        "quota": {"FMP": {"used": used, "limit": P.fmp.quota.limit}},
        "finnhub_ws": hub.finnhub_ws_state,
        "live_clients": len(hub.clients),
    }


@router.get("/symbols")
async def symbol_universe():
    return await symbols.universe()


@router.get("/search")
async def remote_search(q: str = Query(..., min_length=1, max_length=40)):
    """Fallback remote search (Finnhub) when local autocomplete finds nothing."""
    from ..core.cache import fetch
    res = await fetch(f"search:{q.lower()}", 3600, [("Finnhub", lambda: P.finnhub.search(q))], "symbol search")
    return res.to_dict()


@router.get("/quote/{symbol}")
async def quote(symbol: str):
    return (await quotes.get_quote(sym(symbol))).to_dict()


@router.get("/quotes")
async def quotes_batch(symbols: str = Query(..., max_length=4000), ext: bool = False):
    syms = [sym(s) for s in symbols.split(",") if s.strip()][:300]
    out = await quotes.batch_quotes(syms)
    if ext:
        extra = await quotes.extended(syms)
        for s, e in extra.items():
            if s in out:
                out[s]["ext"] = e
    return {"quotes": out}


@router.get("/q/{symbol}")
async def quote_detail(symbol: str):
    return await quotes.quote_detail(sym(symbol))


@router.get("/history/{symbol}")
async def get_history(symbol: str, span: str = "1Y"):
    return (await history.get_history(sym(symbol), span)).to_dict()


@router.get("/tape")
async def get_tape():
    return {"items": await tape.tape()}
