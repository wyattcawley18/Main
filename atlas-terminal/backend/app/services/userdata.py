"""User data in SQLite: watchlists and saved layouts."""
from __future__ import annotations

import json

from ..core.db import get_db

DEFAULT_WL_COLUMNS = ["last", "change", "change_pct", "high", "low", "volume", "time", "source"]


async def ensure_default_watchlist() -> None:
    db = get_db()
    row = await db.fetchone("SELECT COUNT(*) AS n FROM watchlists")
    if row and row["n"] == 0:
        wl_id = await db.execute("INSERT INTO watchlists(name, columns) VALUES(?,?)",
                                 ("Default", json.dumps(DEFAULT_WL_COLUMNS)))
        for i, s in enumerate(["AAPL", "MSFT", "SPY", "NVDA", "AMZN"]):
            await db.execute("INSERT INTO watchlist_items(wl_id, symbol, pos) VALUES(?,?,?)", (wl_id, s, i))


async def list_watchlists() -> list[dict]:
    db = get_db()
    wls = await db.fetchall("SELECT id, name, columns FROM watchlists ORDER BY id")
    items = await db.fetchall("SELECT wl_id, symbol FROM watchlist_items ORDER BY wl_id, pos, symbol")
    by: dict[int, list[str]] = {}
    for it in items:
        by.setdefault(it["wl_id"], []).append(it["symbol"])
    return [{"id": w["id"], "name": w["name"], "columns": json.loads(w["columns"]), "symbols": by.get(w["id"], [])}
            for w in wls]


async def create_watchlist(name: str, columns: list[str] | None = None) -> int:
    name = name.strip()[:60]
    if not name:
        raise ValueError("watchlist name required")
    return await get_db().execute("INSERT INTO watchlists(name, columns) VALUES(?,?)",
                                  (name, json.dumps(columns or DEFAULT_WL_COLUMNS)))


async def update_watchlist(wl_id: int, name: str | None = None, columns: list[str] | None = None) -> None:
    db = get_db()
    if name is not None:
        await db.execute("UPDATE watchlists SET name=? WHERE id=?", (name.strip()[:60], wl_id))
    if columns is not None:
        await db.execute("UPDATE watchlists SET columns=? WHERE id=?", (json.dumps(columns), wl_id))


async def delete_watchlist(wl_id: int) -> None:
    db = get_db()
    await db.execute("DELETE FROM watchlist_items WHERE wl_id=?", (wl_id,))
    await db.execute("DELETE FROM watchlists WHERE id=?", (wl_id,))


async def add_symbols(wl_id: int, symbols: list[str]) -> None:
    db = get_db()
    row = await db.fetchone("SELECT COALESCE(MAX(pos), -1) AS p FROM watchlist_items WHERE wl_id=?", (wl_id,))
    pos = (row["p"] if row else -1) + 1
    for s in symbols:
        await db.execute("INSERT OR IGNORE INTO watchlist_items(wl_id, symbol, pos) VALUES(?,?,?)", (wl_id, s, pos))
        pos += 1


async def remove_symbol(wl_id: int, symbol: str) -> None:
    await get_db().execute("DELETE FROM watchlist_items WHERE wl_id=? AND symbol=?", (wl_id, symbol))


async def reorder(wl_id: int, symbols: list[str]) -> None:
    db = get_db()
    for i, s in enumerate(symbols):
        await db.execute("UPDATE watchlist_items SET pos=? WHERE wl_id=? AND symbol=?", (i, wl_id, s))


# ------------------------------------------------------------------ layouts
async def list_layouts() -> list[dict]:
    rows = await get_db().fetchall("SELECT name, payload, updated FROM layouts ORDER BY name")
    return [{"name": r["name"], "layout": json.loads(r["payload"]), "updated": r["updated"]} for r in rows]


async def save_layout(name: str, layout: dict) -> None:
    name = name.strip()[:60]
    if not name:
        raise ValueError("layout name required")
    await get_db().execute(
        "INSERT INTO layouts(name, payload, updated) VALUES(?,?,unixepoch()) "
        "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload, updated=excluded.updated",
        (name, json.dumps(layout)))


async def delete_layout(name: str) -> None:
    await get_db().execute("DELETE FROM layouts WHERE name=?", (name,))
