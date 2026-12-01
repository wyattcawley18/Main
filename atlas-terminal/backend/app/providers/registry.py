"""Provider instances. Services reference these by role; swap/reorder chains in services/ only."""
from __future__ import annotations

from .coingecko import CoinGecko
from .finnhub import Finnhub
from .fmp import FMP
from .frankfurter import Frankfurter
from .fred import FRED
from .openfigi import OpenFIGI
from .sec import SEC
from .ssga import SSGA
from .treasury import Treasury
from .yahoo import Yahoo


class Registry:
    def __init__(self) -> None:
        self.reset()

    def reset(self, **overrides) -> None:
        self.finnhub = overrides.get("finnhub") or Finnhub()
        self.fmp = overrides.get("fmp") or FMP()
        self.sec = overrides.get("sec") or SEC()
        self.yahoo = overrides.get("yahoo") or Yahoo()
        self.treasury = overrides.get("treasury") or Treasury()
        self.fx = overrides.get("fx") or Frankfurter()
        self.coingecko = overrides.get("coingecko") or CoinGecko()
        self.fred = overrides.get("fred") or FRED()
        self.ssga = overrides.get("ssga") or SSGA()
        self.openfigi = overrides.get("openfigi") or OpenFIGI()
        for k, v in overrides.items():
            setattr(self, k, v)

    def configured(self) -> dict[str, bool]:
        return {
            "Finnhub": bool(self.finnhub.key),
            "FMP": bool(self.fmp.key),
            "SEC EDGAR": bool(self.sec.user_agent and "@" in self.sec.user_agent),
            "Yahoo (yfinance)": True,
            "FRED": bool(self.fred.key),
            "CoinGecko": True,
            "OpenFIGI": True,
        }


P = Registry()
