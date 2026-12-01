"""Phase C: EARN (earnings deep-dive), ETF (holdings, overlap, look-through exposure), MACRO (FRED dashboard)."""
from __future__ import annotations

from fastapi import APIRouter, Query

from ..services import earn, etf, macro
from .common import sym

router = APIRouter(prefix="/api")


@router.get("/earn/{symbol}")
async def earnings(symbol: str):
    return await earn.earnings(sym(symbol))


@router.get("/etf/overlap")
async def etf_overlap(a: str = Query(...), b: str = Query(...)):
    return await etf.compare(sym(a), sym(b))


@router.get("/etf/exposure")
async def etf_exposure(portfolio: str = "Main"):
    return await etf.my_exposure(portfolio)


@router.get("/etf/{symbol}")
async def etf_holdings(symbol: str):
    return await etf.holdings(sym(symbol))


@router.get("/macro")
async def macro_dashboard():
    return await macro.dashboard()
