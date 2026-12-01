"""Phase B: INST (13F tracker) and INSD (insider feed)."""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ..services import insd, inst
from .common import sym

router = APIRouter(prefix="/api")


class Tracked(BaseModel):
    funds: list[dict]


class AlertCfg(BaseModel):
    enabled: bool
    min_value: float


@router.get("/inst/tracked")
async def tracked():
    return {"funds": await inst.tracked(), "shortlist": [{"cik": c, "name": n} for c, n in inst.SHORTLIST]}


@router.put("/inst/tracked")
async def set_tracked(body: Tracked):
    await inst.set_tracked(body.funds)
    return {"ok": True}


@router.get("/inst/search")
async def search(q: str = Query(..., min_length=2, max_length=60)):
    return {"results": await inst.search(q)}


@router.get("/inst/fund/{cik}")
async def fund(cik: int, period: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    return await inst.fund(cik, period)


@router.get("/inst/holders/{symbol}")
async def holders(symbol: str):
    return await inst.holders_of(sym(symbol))


@router.get("/inst/mapping")
async def mapping():
    return inst.mapping_status()


@router.get("/insd")
async def insd_feed(code: str = "P", min_value: float = 0, scope: str = Query("all", pattern="^(all|watchlists|holdings|mine)$"),
                    days: int = Query(30, ge=1, le=365), ticker: str | None = None, clusters: bool = False, derivative: bool = False):
    return await insd.feed(code or None if code != "ALL" else None, min_value, scope, days, sym(ticker) if ticker else None, clusters, derivative)


@router.put("/insd/alert")
async def insd_alert(body: AlertCfg):
    await insd.set_alert_config(body.enabled, body.min_value)
    return {"ok": True}
