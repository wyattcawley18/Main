"""Phase D: STRAT (options strategy builder) and BACKTEST. Strategy payoffs and backtests are labelled SIMULATED / model."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ..services import backtest as BT
from ..services import strat as S
from ..services.tools import option_chain
from .common import sym

router = APIRouter(prefix="/api")


class TemplateIn(BaseModel):
    symbol: str
    name: str
    expiry: str
    expiry2: str | None = None
    width: int = 1


class AnalyzeIn(BaseModel):
    symbol: str
    legs: list[dict]
    mode: str = "mid"


@router.get("/strat/templates")
async def templates():
    return {"templates": [{"id": k, "name": v} for k, v in S.TEMPLATES.items()]}


@router.post("/strat/template")
async def template(body: TemplateIn):
    ch = await option_chain(sym(body.symbol), body.expiry)
    if ch["spot"] is None:
        raise S.StratError("no current price for the underlying")
    if body.name == "calendar" and body.expiry2:
        ch2 = await option_chain(sym(body.symbol), body.expiry2)
        strikes = sorted({r["strike"] for r in ch["rows"] if r.get("call")} & {r["strike"] for r in ch2["rows"] if r.get("call")})
    else:
        # only strikes listed for both calls and puts (avoids picking a strike that exists on one side only)
        strikes = sorted(r["strike"] for r in ch["rows"] if r.get("call") and r.get("put"))
    legs = S.template_legs(body.name, ch["spot"], strikes, ch["expiration"], body.expiry2, body.width)
    return {"legs": legs, "spot": ch["spot"], "expiry": ch["expiration"]}


@router.post("/strat/analyze")
async def analyze(body: AnalyzeIn):
    return await S.analyze(sym(body.symbol), body.legs, body.mode)


@router.get("/backtest/strategies")
async def strategies():
    return {"strategies": [{"id": k, "name": v, "multi": k in BT.MULTI} for k, v in BT.STRATEGIES.items()]}


@router.post("/backtest")
async def backtest(body: dict):
    return await BT.run(body)
