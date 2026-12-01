"""Ticker universe for local fuzzy autocomplete: SEC listed companies + a small supplemental list of
indices/ETFs/futures/FX/crypto that aren't SEC filers. Names are static reference data."""
from __future__ import annotations

import re

from ..core.cache import TTL, fetch
from ..core.models import DataUnavailable
from ..providers.registry import P

SYMBOL_RE = re.compile(r"^[A-Z0-9^=.\-/]{1,20}$")

SUPPLEMENTAL: list[tuple[str, str, str]] = [
    ("^GSPC", "S&P 500 Index", "INDEX"), ("^DJI", "Dow Jones Industrial Average", "INDEX"),
    ("^IXIC", "Nasdaq Composite", "INDEX"), ("^NDX", "Nasdaq-100", "INDEX"), ("^RUT", "Russell 2000", "INDEX"),
    ("^VIX", "CBOE Volatility Index", "INDEX"), ("^GSPTSE", "S&P/TSX Composite", "INDEX"),
    ("^BVSP", "Bovespa", "INDEX"), ("^MXX", "IPC Mexico", "INDEX"), ("^FTSE", "FTSE 100", "INDEX"),
    ("^GDAXI", "DAX", "INDEX"), ("^FCHI", "CAC 40", "INDEX"), ("^STOXX50E", "Euro Stoxx 50", "INDEX"),
    ("^IBEX", "IBEX 35", "INDEX"), ("FTSEMIB.MI", "FTSE MIB", "INDEX"), ("^AEX", "AEX", "INDEX"),
    ("^SSMI", "SMI", "INDEX"), ("^N225", "Nikkei 225", "INDEX"), ("^HSI", "Hang Seng", "INDEX"),
    ("000001.SS", "SSE Composite", "INDEX"), ("^KS11", "KOSPI", "INDEX"), ("^AXJO", "S&P/ASX 200", "INDEX"),
    ("^BSESN", "BSE Sensex", "INDEX"), ("^TWII", "TAIEX", "INDEX"), ("^STI", "Straits Times", "INDEX"),
    ("^TNX", "US 10Y Treasury Yield (CBOE, x10 until 2023)", "INDEX"),
    ("QQQ", "Invesco QQQ Trust", "ETF"), ("IWM", "iShares Russell 2000 ETF", "ETF"),
    ("DIA", "SPDR Dow Jones Industrial Average ETF", "ETF"), ("VOO", "Vanguard S&P 500 ETF", "ETF"),
    ("VTI", "Vanguard Total Stock Market ETF", "ETF"), ("EFA", "iShares MSCI EAFE ETF", "ETF"),
    ("EEM", "iShares MSCI Emerging Markets ETF", "ETF"), ("TLT", "iShares 20+ Year Treasury Bond ETF", "ETF"),
    ("IEF", "iShares 7-10 Year Treasury Bond ETF", "ETF"), ("HYG", "iShares iBoxx High Yield Corp Bond ETF", "ETF"),
    ("LQD", "iShares iBoxx Investment Grade Corp Bond ETF", "ETF"), ("SLV", "iShares Silver Trust", "ETF"),
    ("USO", "United States Oil Fund", "ETF"), ("UNG", "United States Natural Gas Fund", "ETF"),
    ("CPER", "United States Copper Index Fund", "ETF"), ("DBA", "Invesco DB Agriculture Fund", "ETF"),
    ("XLK", "Technology Select Sector SPDR", "ETF"), ("XLF", "Financial Select Sector SPDR", "ETF"),
    ("XLE", "Energy Select Sector SPDR", "ETF"), ("XLV", "Health Care Select Sector SPDR", "ETF"),
    ("XLY", "Consumer Discretionary Select Sector SPDR", "ETF"), ("XLP", "Consumer Staples Select Sector SPDR", "ETF"),
    ("XLI", "Industrial Select Sector SPDR", "ETF"), ("XLU", "Utilities Select Sector SPDR", "ETF"),
    ("XLB", "Materials Select Sector SPDR", "ETF"), ("XLRE", "Real Estate Select Sector SPDR", "ETF"),
    ("XLC", "Communication Services Select Sector SPDR", "ETF"),
    ("CL=F", "Crude Oil WTI Futures", "FUTURE"), ("BZ=F", "Brent Crude Futures", "FUTURE"),
    ("NG=F", "Natural Gas Futures", "FUTURE"), ("GC=F", "Gold Futures", "FUTURE"), ("SI=F", "Silver Futures", "FUTURE"),
    ("HG=F", "Copper Futures", "FUTURE"), ("ZC=F", "Corn Futures", "FUTURE"), ("ZW=F", "Wheat Futures", "FUTURE"),
    ("ZS=F", "Soybean Futures", "FUTURE"), ("ES=F", "E-mini S&P 500 Futures", "FUTURE"),
    ("EURUSD=X", "EUR/USD", "FX"), ("USDJPY=X", "USD/JPY", "FX"), ("GBPUSD=X", "GBP/USD", "FX"),
    ("AUDUSD=X", "AUD/USD", "FX"), ("USDCAD=X", "USD/CAD", "FX"), ("USDCHF=X", "USD/CHF", "FX"),
    ("DX-Y.NYB", "US Dollar Index", "INDEX"),
    ("BTC-USD", "Bitcoin USD", "CRYPTO"), ("ETH-USD", "Ethereum USD", "CRYPTO"), ("SOL-USD", "Solana USD", "CRYPTO"),
]


def normalize(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    if not SYMBOL_RE.match(s):
        raise ValueError(f"invalid symbol: {symbol!r}")
    return s


async def universe() -> dict:
    """Compact list [[symbol, name, exchange], ...] plus meta."""
    rows: list[list] = []
    seen: set[str] = set()
    meta = None
    note = None
    try:
        sec = await fetch("sec:tickers", TTL["symbols"], [("SEC EDGAR", P.sec.company_tickers)], "ticker list")
        meta = sec.meta.to_dict()
        for r in sec.data:
            t = (r.get("ticker") or "").upper()
            if t and t not in seen and SYMBOL_RE.match(t):
                seen.add(t)
                rows.append([t, r.get("name") or "", r.get("exchange") or ""])
    except DataUnavailable as e:
        note = f"SEC ticker list unavailable ({e.reason}); autocomplete limited to built-in list + remote search"
    for sym, name, kind in SUPPLEMENTAL:
        if sym not in seen:
            seen.add(sym)
            rows.append([sym, name, kind])
    return {"rows": rows, "meta": meta, "note": note}
