"""Phase 2 equity functions: FIN, EST, CMP, NEWS, FIL, OWN, DIV."""
from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel

from ..services import dividends, estimates, fin, filings, news, ownership, peers
from .common import sym

router = APIRouter(prefix="/api")


@router.get("/fin/{symbol}")
async def fin_statement(symbol: str, statement: str = "income", period: str = "annual", years: int = Query(5, ge=1, le=10), source: str = "auto"):
    return await fin.statement(sym(symbol), statement, period, years, source)


@router.get("/est/{symbol}")
async def est(symbol: str):
    return await estimates.estimates(sym(symbol))


@router.get("/cmp/{symbol}")
async def cmp(symbol: str):
    return await peers.compare(sym(symbol))


class PeersIn(BaseModel):
    peers: list[str]


@router.put("/cmp/{symbol}/peers")
async def cmp_set_peers(symbol: str, body: PeersIn):
    await peers.set_peers(sym(symbol), [sym(p) for p in body.peers])
    return {"ok": True}


@router.delete("/cmp/{symbol}/peers")
async def cmp_reset_peers(symbol: str):
    await peers.reset_peers(sym(symbol))
    return {"ok": True}


@router.get("/news")
async def market_news():
    return await news.news(None)


@router.get("/news/{symbol}")
async def ticker_news(symbol: str):
    return await news.news(sym(symbol))


@router.get("/filings/{symbol}")
async def filing_list(symbol: str):
    return await filings.filings(sym(symbol))


@router.get("/filing-doc")
async def filing_doc(url: str = Query(..., max_length=500)):
    body, ctype = await filings.document(url)
    return Response(content=body, media_type=ctype, headers={
        "Content-Security-Policy": "script-src 'none'; object-src 'none'; frame-ancestors 'self'",
        "Cache-Control": "private, max-age=21600"})


@router.get("/own/{symbol}")
async def own(symbol: str):
    return await ownership.ownership(sym(symbol))


@router.get("/div/{symbol}")
async def div(symbol: str):
    return await dividends.dividends(sym(symbol))
