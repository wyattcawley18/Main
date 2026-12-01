"""SQLite storage: persistent cache, provider quotas, and user data (watchlists, layouts, portfolio, alerts)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY, payload TEXT NOT NULL, stored REAL NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS quota (
    provider TEXT NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (provider, day));
CREATE TABLE IF NOT EXISTS watchlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
    columns TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL DEFAULT (unixepoch()));
CREATE TABLE IF NOT EXISTS watchlist_items (
    wl_id INTEGER NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
    symbol TEXT NOT NULL, pos INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (wl_id, symbol));
CREATE TABLE IF NOT EXISTS layouts (
    name TEXT PRIMARY KEY, payload TEXT NOT NULL, updated REAL NOT NULL DEFAULT (unixepoch()));
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, portfolio TEXT NOT NULL DEFAULT 'Main',
    symbol TEXT NOT NULL, qty REAL NOT NULL, cost REAL NOT NULL, opened TEXT);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, kind TEXT NOT NULL,
    op TEXT NOT NULL, value REAL NOT NULL, active INTEGER NOT NULL DEFAULT 1,
    created REAL NOT NULL DEFAULT (unixepoch()), triggered_at REAL, triggered_price REAL, note TEXT);
CREATE TABLE IF NOT EXISTS screens (
    name TEXT PRIMARY KEY, payload TEXT NOT NULL, updated REAL NOT NULL DEFAULT (unixepoch()));
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if self._conn:
            return
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        assert self._conn, "database not connected"
        return self._conn

    async def execute(self, sql: str, params: tuple | list = ()) -> int:
        async with self._lock:
            cur = await self.conn.execute(sql, params)
            await self.conn.commit()
            return cur.lastrowid or cur.rowcount

    async def fetchall(self, sql: str, params: tuple | list = ()) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute(sql, params)
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def fetchone(self, sql: str, params: tuple | list = ()) -> dict | None:
        rows = await self.fetchall(sql, params)
        return rows[0] if rows else None

    # ------------------------------------------------------------ kv helpers
    async def kv_get(self, k: str, default: Any = None) -> Any:
        row = await self.fetchone("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(row["v"]) if row else default

    async def kv_set(self, k: str, v: Any) -> None:
        await self.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))


db: Database | None = None


def get_db() -> Database:
    assert db is not None, "database not initialised"
    return db


async def init_db(path: Path | str) -> Database:
    global db
    db = Database(path)
    await db.connect()
    return db
