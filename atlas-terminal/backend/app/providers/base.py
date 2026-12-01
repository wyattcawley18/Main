"""Provider interfaces: one per data type. Services pick an ordered chain of providers per type,
so a source can be swapped or re-ordered without touching routers or the UI.

All methods return `Sourced(data, meta)` or raise a `ProviderError` subclass.
Providers never invent values: anything missing is returned as None.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..core.models import Sourced


@runtime_checkable
class QuoteProvider(Protocol):
    name: str
    async def quote(self, symbol: str) -> Sourced: ...
    """data: {symbol, last, change, change_pct, open, high, low, prev_close, volume?, bid?, ask?, ...}"""


@runtime_checkable
class HistoryProvider(Protocol):
    name: str
    async def history(self, symbol: str, span: str) -> Sourced: ...
    """span: one of 1D 5D 1M 6M YTD 1Y 5Y MAX. data: {interval, bars:[{t,o,h,l,c,v}]}"""


@runtime_checkable
class FundamentalsProvider(Protocol):
    name: str
    async def profile(self, symbol: str) -> Sourced: ...
    async def statements(self, symbol: str, kind: str, period: str, limit: int) -> Sourced: ...
    async def estimates(self, symbol: str) -> Sourced: ...
    async def peers(self, symbol: str) -> Sourced: ...


@runtime_checkable
class NewsProvider(Protocol):
    name: str
    async def company_news(self, symbol: str, days: int) -> Sourced: ...
    async def market_news(self) -> Sourced: ...


@runtime_checkable
class FilingsProvider(Protocol):
    name: str
    async def filings(self, symbol: str) -> Sourced: ...
    async def institutional_holders(self, symbol: str) -> Sourced: ...


@runtime_checkable
class MacroProvider(Protocol):
    name: str
    async def series(self, series_id: str, start: str | None = None) -> Sourced: ...


@runtime_checkable
class FxProvider(Protocol):
    name: str
    async def rates(self, base: str, symbols: list[str]) -> Sourced: ...


@runtime_checkable
class CryptoProvider(Protocol):
    name: str
    async def markets(self, limit: int) -> Sourced: ...


@runtime_checkable
class OptionsProvider(Protocol):
    name: str
    async def expirations(self, symbol: str) -> Sourced: ...
    async def chain(self, symbol: str, expiration: str) -> Sourced: ...
