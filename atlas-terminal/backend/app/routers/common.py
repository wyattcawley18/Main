from __future__ import annotations

from fastapi import HTTPException

from ..services.symbols import normalize


def sym(symbol: str) -> str:
    try:
        return normalize(symbol)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
