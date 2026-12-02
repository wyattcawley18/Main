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
CREATE TABLE IF NOT EXISTS paper_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
    account_type TEXT NOT NULL DEFAULT 'cash', starting_cash REAL NOT NULL, cash REAL NOT NULL,
    settings TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL DEFAULT (unixepoch()));
CREATE TABLE IF NOT EXISTS paper_positions (
    account_id INTEGER NOT NULL, symbol TEXT NOT NULL, qty REAL NOT NULL, avg_cost REAL NOT NULL,
    opened REAL NOT NULL DEFAULT (unixepoch()), PRIMARY KEY (account_id, symbol));
CREATE TABLE IF NOT EXISTS paper_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, symbol TEXT NOT NULL,
    side TEXT NOT NULL, qty REAL NOT NULL, order_type TEXT NOT NULL, limit_price REAL, stop_price REAL,
    trail_amount REAL, trail_percent REAL, trail_ref REAL, triggered INTEGER NOT NULL DEFAULT 0,
    tif TEXT NOT NULL DEFAULT 'DAY', session_date TEXT, status TEXT NOT NULL, reason TEXT,
    parent_id INTEGER, oco_group INTEGER, role TEXT, extended INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL DEFAULT (unixepoch()), updated REAL NOT NULL DEFAULT (unixepoch()),
    filled_at REAL, fill_price REAL);
CREATE INDEX IF NOT EXISTS paper_orders_status ON paper_orders(status);
CREATE TABLE IF NOT EXISTS paper_fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, account_id INTEGER NOT NULL,
    symbol TEXT NOT NULL, side TEXT NOT NULL, qty REAL NOT NULL, price REAL NOT NULL,
    commission REAL NOT NULL DEFAULT 0, fees REAL NOT NULL DEFAULT 0, realized REAL,
    quote TEXT NOT NULL, note TEXT, filled_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS paper_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, kind TEXT NOT NULL,
    symbol TEXT, amount REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'done', details TEXT,
    ref_key TEXT UNIQUE, effective TEXT, at REAL NOT NULL DEFAULT (unixepoch()));
CREATE TABLE IF NOT EXISTS paper_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, fill_id INTEGER, order_id INTEGER,
    symbol TEXT, note TEXT NOT NULL, at REAL NOT NULL DEFAULT (unixepoch()));
CREATE TABLE IF NOT EXISTS cusip_map (
    cusip TEXT PRIMARY KEY, ticker TEXT, name TEXT, exch TEXT, security_type TEXT, figi TEXT,
    found INTEGER NOT NULL, mapped_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS cusip_map_ticker ON cusip_map(ticker);
CREATE TABLE IF NOT EXISTS insider_filings (
    accession TEXT PRIMARY KEY, path TEXT, filed TEXT, status TEXT NOT NULL, error TEXT, fetched REAL);
CREATE TABLE IF NOT EXISTS insider_tx (
    id INTEGER PRIMARY KEY AUTOINCREMENT, accession TEXT NOT NULL, filed TEXT, issuer_cik INTEGER, issuer TEXT,
    ticker TEXT, owner TEXT, owner_cik INTEGER, roles TEXT, title TEXT, code TEXT, acq_disp TEXT, tx_date TEXT,
    shares REAL, price REAL, value REAL, owned_after REAL, ownership TEXT, security TEXT, derivative INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS insider_tx_ticker ON insider_tx(ticker, tx_date);
CREATE INDEX IF NOT EXISTS insider_tx_filed ON insider_tx(filed);
CREATE TABLE IF NOT EXISTS paper_option_positions (
    account_id INTEGER NOT NULL, contract TEXT NOT NULL, underlying TEXT NOT NULL, kind TEXT NOT NULL,
    strike REAL NOT NULL, expiry TEXT NOT NULL, qty REAL NOT NULL, avg_cost REAL NOT NULL,
    opened REAL NOT NULL DEFAULT (unixepoch()), PRIMARY KEY (account_id, contract));
CREATE TABLE IF NOT EXISTS paper_combo_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, underlying TEXT NOT NULL, legs TEXT NOT NULL,
    quantity REAL NOT NULL, order_type TEXT NOT NULL, limit_net REAL, tif TEXT NOT NULL DEFAULT 'DAY', session_date TEXT,
    status TEXT NOT NULL, reason TEXT, strategy TEXT, created REAL NOT NULL DEFAULT (unixepoch()),
    updated REAL NOT NULL DEFAULT (unixepoch()), filled_at REAL, fill_net REAL);
CREATE INDEX IF NOT EXISTS paper_combo_status ON paper_combo_orders(status);
CREATE TABLE IF NOT EXISTS ledger_tx (
    id INTEGER PRIMARY KEY AUTOINCREMENT, portfolio TEXT NOT NULL DEFAULT 'Main', date TEXT NOT NULL, type TEXT NOT NULL,
    symbol TEXT, qty REAL, price REAL, amount REAL, fees REAL NOT NULL DEFAULT 0, lots TEXT, note TEXT, source TEXT,
    ext_id TEXT, meta TEXT, created REAL NOT NULL DEFAULT (unixepoch()));
CREATE INDEX IF NOT EXISTS ledger_tx_pf ON ledger_tx(portfolio, date);
CREATE TABLE IF NOT EXISTS ledger_dismissed (portfolio TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (portfolio, key));
CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id INTEGER, kind TEXT NOT NULL, symbol TEXT, title TEXT NOT NULL,
    message TEXT, data TEXT, dedupe_key TEXT UNIQUE, delivery TEXT, at REAL NOT NULL DEFAULT (unixepoch()));
CREATE INDEX IF NOT EXISTS alert_events_at ON alert_events(at);
CREATE TABLE IF NOT EXISTS briefs (
    day TEXT PRIMARY KEY, generated_at REAL NOT NULL, trigger TEXT, content TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS paper_equity (
    account_id INTEGER NOT NULL, day TEXT NOT NULL, equity REAL NOT NULL, cash REAL NOT NULL,
    complete INTEGER NOT NULL DEFAULT 1, at REAL NOT NULL, PRIMARY KEY (account_id, day));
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
        await self._migrate()
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.commit()

    async def _migrate(self) -> None:
        """Additive column migrations for databases created by earlier versions."""
        cols = {r[1] for r in await (await self._conn.execute("PRAGMA table_info(paper_fills)")).fetchall()}
        if "combo_id" not in cols:
            await self._conn.execute("ALTER TABLE paper_fills ADD COLUMN combo_id INTEGER")
        acols = {r[1] for r in await (await self._conn.execute("PRAGMA table_info(alerts)")).fetchall()}
        for col in ("params", "channels", "last_state"):
            if col not in acols:
                await self._conn.execute(f"ALTER TABLE alerts ADD COLUMN {col} TEXT")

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
            try:
                cur = await self.conn.execute(sql, params)
                await self.conn.commit()
            except Exception:
                # sqlite3 opens an implicit transaction before a write; a failed write (e.g. a UNIQUE conflict)
                # must not leave it open, or the next BEGIN fails with "transaction within a transaction"
                await self.conn.rollback()
                raise
            return cur.lastrowid or cur.rowcount

    def tx(self):
        """All-or-nothing block: `async with db.tx() as conn: await conn.execute(...)`."""
        return _Tx(self)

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


class _Tx:
    def __init__(self, db: "Database"):
        self.db = db

    async def __aenter__(self):
        await self.db._lock.acquire()
        await self.db.conn.execute("BEGIN")
        return self.db.conn

    async def __aexit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                await self.db.conn.commit()
            else:
                await self.db.conn.rollback()
        finally:
            self.db._lock.release()
        return False


db: Database | None = None


def get_db() -> Database:
    assert db is not None, "database not initialised"
    return db


async def init_db(path: Path | str) -> Database:
    global db
    db = Database(path)
    await db.connect()
    return db
