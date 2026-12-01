from __future__ import annotations

from fastapi import APIRouter

from ..services import company
from .common import sym

router = APIRouter(prefix="/api")


@router.get("/des/{symbol}")
async def des(symbol: str):
    return await company.des(sym(symbol))
