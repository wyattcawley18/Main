"""Phase 3 market monitors."""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Query

from ..services import monitors as M

router = APIRouter(prefix="/api")
FRED_ID = re.compile(r"^[A-Z0-9_]{1,40}$")


@router.get("/wm")
async def wm():
    return await M.world()


@router.get("/mov")
async def mov(source: str = Query("yahoo", pattern="^(yahoo|fmp)$")):
    return await M.movers(source)


@router.get("/heat")
async def heat():
    return await M.heatmap()


@router.get("/fx")
async def fx():
    return await M.fx()


@router.get("/crv")
async def crv():
    return await M.curve()


@router.get("/cmdty")
async def cmdty():
    return await M.commodities()


@router.get("/crypto")
async def crypto():
    return await M.crypto()


@router.get("/eco/calendar")
async def eco_calendar():
    return await M.eco_calendar()


@router.get("/eco/catalog")
async def eco_catalog():
    return M.eco_catalog()


@router.get("/eco/search")
async def eco_search(q: str = Query(..., min_length=2, max_length=60)):
    return await M.eco_search(q)


@router.get("/eco/series/{series_id}")
async def eco_series(series_id: str, years: int = Query(10, ge=1, le=80)):
    sid = series_id.upper()
    if not FRED_ID.match(sid):
        raise HTTPException(400, "invalid FRED series id")
    return await M.eco_series(sid, years)


@router.get("/cal")
async def cal(week: str = Query("this", pattern="^(this|next)$")):
    return await M.earnings_calendar(week)
