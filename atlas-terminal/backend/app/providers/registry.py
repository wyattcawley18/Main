"""Provider instances. Services reference these by role; swap/reorder chains in services/ only."""
from __future__ import annotations

from .finnhub import Finnhub
from .fmp import FMP
from .sec import SEC
from .yahoo import Yahoo


class Registry:
    def __init__(self) -> None:
        self.reset()

    def reset(self, **overrides) -> None:
        self.finnhub = overrides.get("finnhub") or Finnhub()
        self.fmp = overrides.get("fmp") or FMP()
        self.sec = overrides.get("sec") or SEC()
        self.yahoo = overrides.get("yahoo") or Yahoo()
        for k, v in overrides.items():
            setattr(self, k, v)

    def configured(self) -> dict[str, bool]:
        return {
            "Finnhub": bool(self.finnhub.key),
            "FMP": bool(self.fmp.key),
            "SEC EDGAR": bool(self.sec.user_agent and "@" in self.sec.user_agent),
            "Yahoo (yfinance)": True,
        }


P = Registry()
