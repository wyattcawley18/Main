from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..services import userdata as U
from .common import sym

router = APIRouter(prefix="/api")


class WLCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    columns: list[str] | None = None


class WLUpdate(BaseModel):
    name: str | None = None
    columns: list[str] | None = None


class Symbols(BaseModel):
    symbols: list[str]


class LayoutIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    layout: dict


@router.get("/watchlists")
async def watchlists():
    return {"watchlists": await U.list_watchlists()}


@router.post("/watchlists")
async def create_wl(body: WLCreate):
    return {"id": await U.create_watchlist(body.name, body.columns)}


@router.patch("/watchlists/{wl_id}")
async def update_wl(wl_id: int, body: WLUpdate):
    await U.update_watchlist(wl_id, body.name, body.columns)
    return {"ok": True}


@router.delete("/watchlists/{wl_id}")
async def delete_wl(wl_id: int):
    await U.delete_watchlist(wl_id)
    return {"ok": True}


@router.post("/watchlists/{wl_id}/symbols")
async def add_syms(wl_id: int, body: Symbols):
    await U.add_symbols(wl_id, [sym(s) for s in body.symbols])
    return {"ok": True}


@router.put("/watchlists/{wl_id}/order")
async def reorder(wl_id: int, body: Symbols):
    await U.reorder(wl_id, [sym(s) for s in body.symbols])
    return {"ok": True}


@router.delete("/watchlists/{wl_id}/symbols/{symbol}")
async def remove_sym(wl_id: int, symbol: str):
    await U.remove_symbol(wl_id, sym(symbol))
    return {"ok": True}


@router.get("/layouts")
async def layouts():
    return {"layouts": await U.list_layouts()}


@router.post("/layouts")
async def save_layout(body: LayoutIn):
    await U.save_layout(body.name, body.layout)
    return {"ok": True}


@router.delete("/layouts/{name}")
async def delete_layout(name: str):
    await U.delete_layout(name)
    return {"ok": True}
