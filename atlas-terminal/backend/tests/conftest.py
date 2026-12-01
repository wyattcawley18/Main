"""Test fixtures. Tests never touch the network: HTTP is mocked with respx, Yahoo with a fake."""
from __future__ import annotations

import os

import pytest

os.environ["ATLAS_NO_WARM"] = "1"

from app.core import cache as cachemod
from app.core import db as dbmod
from app.core import health, http
from app.core.models import NotFound, Sourced
from app.core.markets import market_meta
from app.core.models import utcnow
from app.providers.finnhub import Finnhub
from app.providers.fmp import FMP
from app.providers.registry import P
from app.providers.sec import SEC


class FakeYahoo:
    """Deterministic stand-in for yfinance. `quotes_data` maps symbol -> quote dict."""
    name = "Yahoo (yfinance)"

    def __init__(self, quotes_data: dict | None = None, fail: Exception | None = None):
        self.quotes_data = quotes_data or {}
        self.fail = fail
        self.calls: list = []

    async def quotes(self, symbols):
        self.calls.append(("quotes", tuple(symbols)))
        if self.fail:
            raise self.fail
        return {s: Sourced({"symbol": s, **self.quotes_data[s]}, market_meta(self.name, utcnow(), s))
                for s in symbols if s in self.quotes_data}

    async def quote(self, symbol):
        res = await self.quotes([symbol])
        if symbol not in res:
            raise NotFound(self.name, f"no quote for {symbol}")
        return res[symbol]

    async def history(self, symbol, span):
        self.calls.append(("history", symbol, span))
        if self.fail:
            raise self.fail
        raise NotFound(self.name, f"no price history for {symbol}")

    async def info(self, symbol):
        if self.fail:
            raise self.fail
        raise NotFound(self.name, f"no quote summary for {symbol}")

    async def intraday_vwap(self, symbol):
        raise NotFound(self.name, "no intraday volume to compute VWAP")


@pytest.fixture(autouse=True)
async def clean_state(tmp_path):
    await dbmod.init_db(tmp_path / "test.sqlite3")
    cachemod.cache.clear()
    health.reset()
    http._key_rejected_until.clear()
    http.set_client(None)
    P.reset(finnhub=Finnhub(key="test-finnhub"), fmp=FMP(key="test-fmp", daily_limit=5),
            sec=SEC(user_agent="Atlas Tests tests@example.org"), yahoo=FakeYahoo())
    yield
    await http.close()
    await dbmod.db.close()
    dbmod.db = None
