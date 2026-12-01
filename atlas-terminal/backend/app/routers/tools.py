"""Phase 4 tools: SCR, OPT, PORT, ALRT, CORR."""
from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ..services import tools as T
from .common import sym

router = APIRouter(prefix="/api")


class ScreenIn(BaseModel):
    criteria: dict = {}
    sort: str = "market_cap"
    asc: bool = False
    limit: int = Field(100, ge=1, le=250)
    name: str | None = None


@router.get("/scr/meta")
async def scr_meta():
    return {"sectors": T.SECTORS, "exchanges": T.EXCHANGES, "sorts": list(T.SORTS), "screens": await T.list_screens()}


@router.post("/scr/run")
async def scr_run(body: ScreenIn):
    return await T.screen(body.criteria, body.sort, body.asc, body.limit)


@router.post("/scr/screens")
async def scr_save(body: ScreenIn):
    await T.save_screen(body.name or "", body.criteria, body.sort, body.asc)
    return {"ok": True}


@router.delete("/scr/screens/{name}")
async def scr_delete(name: str):
    await T.delete_screen(name)
    return {"ok": True}


@router.get("/opt/{symbol}")
async def opt(symbol: str, exp: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    return await T.option_chain(sym(symbol), exp)


@router.get("/corr")
async def corr(symbols: str = Query(..., max_length=400), period: str = Query("1Y", pattern="^(3M|6M|1Y|3Y|5Y)$")):
    return await T.correlation([sym(s) for s in symbols.replace(" ", ",").split(",") if s.strip()], period)


class PositionIn(BaseModel):
    portfolio: str = "Main"
    symbol: str
    qty: float
    cost: float
    opened: str | None = None


class PositionPatch(BaseModel):
    qty: float | None = None
    cost: float | None = None
    opened: str | None = None


@router.get("/port")
async def port(portfolio: str = "Main"):
    return await T.portfolio(portfolio)


@router.get("/port/risk")
async def port_risk(portfolio: str = "Main", period: str = Query("1Y", pattern="^(3M|6M|1Y|3Y|5Y)$"), benchmark: str = "SPY"):
    return await T.portfolio_risk(portfolio, period, sym(benchmark))


@router.post("/port/positions")
async def port_add(body: PositionIn):
    return {"id": await T.add_position(body.portfolio, sym(body.symbol), body.qty, body.cost, body.opened)}


@router.patch("/port/positions/{pid}")
async def port_update(pid: int, body: PositionPatch):
    await T.update_position(pid, body.qty, body.cost, body.opened)
    return {"ok": True}


@router.delete("/port/positions/{pid}")
async def port_delete(pid: int):
    await T.delete_position(pid)
    return {"ok": True}


class AlertIn(BaseModel):
    symbol: str
    kind: str
    value: float
    note: str | None = None


@router.get("/alerts")
async def alerts():
    return {"alerts": await T.list_alerts(), "kinds": T.ALERT_KINDS}


@router.post("/alerts")
async def alert_add(body: AlertIn):
    return {"id": await T.create_alert(sym(body.symbol), body.kind, body.value, body.note)}


@router.delete("/alerts/{aid}")
async def alert_delete(aid: int):
    await T.delete_alert(aid)
    return {"ok": True}


@router.post("/alerts/{aid}/rearm")
async def alert_rearm(aid: int):
    await T.rearm_alert(aid)
    return {"ok": True}
