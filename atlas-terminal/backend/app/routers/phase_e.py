"""Phase E: PORT transaction ledger (lots, performance, dividends, CSV import) and BRIEF (morning briefing)."""
from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from ..config import APP_NAME
from ..services import brief as BR
from ..services import ledger as L
from .common import sym

router = APIRouter(prefix="/api")


class TxIn(BaseModel):
    portfolio: str = "Main"
    type: str
    date: str
    symbol: str | None = None
    qty: float | None = None
    price: float | None = None
    amount: float | None = None
    fees: float = 0
    lots: list[dict] | None = None
    note: str | None = None


class TxPatch(BaseModel):
    type: str | None = None
    date: str | None = None
    symbol: str | None = None
    qty: float | None = None
    price: float | None = None
    amount: float | None = None
    fees: float | None = None
    lots: list[dict] | None = None
    note: str | None = None


class SuggestIn(BaseModel):
    portfolio: str = "Main"
    key: str
    mode: str = "cash"


class ImportIn(BaseModel):
    portfolio: str = "Main"
    text: str
    preset: str | None = None
    mapping: dict | None = None


class BriefCfg(BaseModel):
    enabled: bool = True
    time: str = "08:30"


@router.get("/port/book")
async def book(portfolio: str = "Main"):
    return await L.book(portfolio)


@router.post("/port/ledger")
async def tx_add(body: TxIn):
    t = body.model_dump()
    if t.get("symbol"):
        t["symbol"] = sym(t["symbol"])
    tid = await L.add_tx(body.portfolio, t)
    warning = None
    if t.get("symbol"):
        from ..core.models import DataUnavailable
        from ..services.quotes import get_quote
        try:
            await get_quote(t["symbol"])
        except DataUnavailable:
            warning = f"recorded, but no quote exists for {t['symbol']} — it will show N/A (mistyped, or delisted?)"
    return {"id": tid, "warning": warning}


@router.patch("/port/ledger/{tid}")
async def tx_update(tid: int, body: TxPatch):
    t = {k: v for k, v in body.model_dump().items() if v is not None}
    if t.get("symbol"):
        t["symbol"] = sym(t["symbol"])
    await L.update_tx(tid, t)
    return {"ok": True}


@router.delete("/port/ledger/{tid}")
async def tx_delete(tid: int):
    await L.delete_tx(tid)
    return {"ok": True}


@router.get("/port/suggestions")
async def suggestions(portfolio: str = "Main"):
    return await L.suggestions(portfolio)


@router.post("/port/suggestions/accept")
async def suggestion_accept(body: SuggestIn):
    s = next((x for x in (await L.suggestions(body.portfolio))["suggestions"] if x["key"] == body.key), None)
    if not s:
        raise L.LedgerError("that suggestion is no longer pending")
    return {"id": await L.accept_suggestion(body.portfolio, s, body.mode)}


@router.post("/port/suggestions/dismiss")
async def suggestion_dismiss(body: SuggestIn):
    await L.dismiss(body.portfolio, body.key)
    return {"ok": True}


@router.get("/port/performance")
async def performance(portfolio: str = "Main", benchmark: str = "SPY"):
    return await L.performance(portfolio, sym(benchmark))


@router.get("/port/import/presets")
async def presets():
    return {"presets": L.PRESETS}


def _mapping(body: ImportIn) -> dict:
    if body.mapping:
        return body.mapping
    if body.preset in L.PRESETS:
        return L.PRESETS[body.preset]
    raise L.LedgerError("choose a preset or map the columns")


@router.post("/port/import/preview")
async def import_preview(body: ImportIn):
    return await L.import_csv(body.portfolio, body.text, _mapping(body), commit=False)


@router.post("/port/import/commit")
async def import_commit(body: ImportIn):
    return await L.import_csv(body.portfolio, body.text, _mapping(body), commit=True)


# ------------------------------------------------------------------ BRIEF
@router.get("/brief")
async def brief_index():
    return {"briefs": await BR.list_briefs(), "config": await BR.get_config()}


@router.post("/brief/generate")
async def brief_generate():
    return await BR.generate("manual")


@router.put("/brief/config")
async def brief_config(body: BriefCfg):
    return await BR.set_config(body.enabled, body.time)


@router.get("/brief/{day}")
async def brief_day(day: str):
    b = await BR.get_brief(day)
    if not b:
        raise ValueError(f"no brief saved for {day}")
    return b


@router.get("/brief/{day}/print", response_class=HTMLResponse)
async def brief_print(day: str):
    b = await BR.get_brief(day)
    if not b:
        return HTMLResponse(f"<p>No brief saved for {day}.</p>", status_code=404)
    return HTMLResponse(BR.render_html(b, APP_NAME))
