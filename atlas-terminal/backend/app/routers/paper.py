"""Phase A: paper trading (PAPER, TICKET). Everything here is SIMULATED."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ..services import paper as PA
from ..services import paper_options as PO
from .common import sym

router = APIRouter(prefix="/api/paper")



class AccountIn(BaseModel):
    name: str
    starting_cash: float = 100_000
    account_type: str = "cash"


class AccountPatch(BaseModel):
    name: str | None = None
    account_type: str | None = None
    settings: dict | None = None


class ResetIn(BaseModel):
    starting_cash: float | None = None


class OrderIn(BaseModel):
    symbol: str
    side: str
    order_type: str = "market"
    qty: float | None = None
    amount: float | None = None
    limit_price: float | None = None
    stop_price: float | None = None
    trail_amount: float | None = None
    trail_percent: float | None = None
    tif: str = "DAY"
    extended: bool = False
    bracket: dict | None = None


class OrderPatch(BaseModel):
    qty: float | None = None
    limit_price: float | None = None
    stop_price: float | None = None
    trail_amount: float | None = None
    trail_percent: float | None = None


class JournalIn(BaseModel):
    note: str
    fill_id: int | None = None
    symbol: str | None = None


def _order(body: OrderIn) -> dict:
    d = body.model_dump()
    d["symbol"] = sym(d["symbol"])
    return d


@router.get("/accounts")
async def accounts():
    return {"accounts": await PA.list_accounts()}


@router.post("/accounts")
async def create(body: AccountIn):
    return {"id": await PA.create_account(body.name, body.starting_cash, body.account_type)}


@router.patch("/accounts/{aid}")
async def update(aid: int, body: AccountPatch):
    await PA.update_account(aid, body.account_type, body.settings, body.name)
    return {"ok": True}


@router.post("/accounts/{aid}/reset")
async def reset(aid: int, body: ResetIn):
    await PA.reset_account(aid, body.starting_cash)
    return {"ok": True}


@router.delete("/accounts/{aid}")
async def delete(aid: int):
    await PA.delete_account(aid)
    return {"ok": True}


@router.get("/accounts/{aid}")
async def view(aid: int):
    return await PA.account_view(aid)


@router.get("/accounts/{aid}/history")
async def history(aid: int):
    return await PA.history(aid)


@router.get("/accounts/{aid}/orders")
async def orders(aid: int):
    return {"orders": await PA.orders(aid)}


@router.get("/accounts/{aid}/fills")
async def fills(aid: int):
    return {"fills": await PA.fills(aid)}


@router.get("/accounts/{aid}/events")
async def events(aid: int):
    return {"events": await PA.events(aid)}


@router.get("/accounts/{aid}/journal")
async def journal(aid: int):
    return {"journal": await PA.journal(aid)}


@router.post("/accounts/{aid}/journal")
async def add_journal(aid: int, body: JournalIn):
    return {"id": await PA.add_journal(aid, body.note, body.fill_id, sym(body.symbol) if body.symbol else None)}


@router.delete("/journal/{jid}")
async def del_journal(jid: int):
    await PA.delete_journal(jid)
    return {"ok": True}


@router.post("/accounts/{aid}/preview")
async def preview(aid: int, body: OrderIn):
    return await PA.preview(aid, _order(body))


@router.post("/accounts/{aid}/orders")
async def submit(aid: int, body: OrderIn):
    return await PA.submit(aid, _order(body))


@router.patch("/orders/{oid}")
async def modify(oid: int, body: OrderPatch):
    return await PA.modify_order(oid, body.model_dump(exclude_none=True))


@router.delete("/orders/{oid}")
async def cancel(oid: int):
    await PA.cancel_order(oid)
    return {"ok": True}


# ------------------------------------------------------------------ options / multi-leg combos (SIMULATED)
class CloseIn(BaseModel):
    contract: str
    order_type: str = "market"
    limit_net: float | None = None


@router.post("/accounts/{aid}/combo/preview")
async def combo_preview(aid: int, body: dict):
    return await PO.preview_combo(aid, body)


@router.post("/accounts/{aid}/combos")
async def combo_submit(aid: int, body: dict):
    return await PO.submit_combo(aid, body)


@router.get("/accounts/{aid}/combos")
async def combo_list(aid: int):
    return {"combos": await PO.combos(aid)}


@router.delete("/combos/{cid}")
async def combo_cancel(cid: int):
    await PO.cancel_combo(cid)
    return {"ok": True}


@router.post("/accounts/{aid}/options/close")
async def option_close(aid: int, body: CloseIn):
    return await PO.close_position(aid, body.contract, body.order_type, body.limit_net)
