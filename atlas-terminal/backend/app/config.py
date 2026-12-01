"""Application settings. Branding comes from atlas.config.json (single place to rename)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

_BRAND_FILE = ROOT / "atlas.config.json"
BRAND: dict = json.loads(_BRAND_FILE.read_text(encoding="utf-8")) if _BRAND_FILE.exists() else {}
APP_NAME: str = BRAND.get("app_name", "Atlas Terminal")


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass
class Settings:
    finnhub_key: str = field(default_factory=lambda: _env("FINNHUB_API_KEY"))
    fmp_key: str = field(default_factory=lambda: _env("FMP_API_KEY"))
    fred_key: str = field(default_factory=lambda: _env("FRED_API_KEY"))
    coingecko_key: str = field(default_factory=lambda: _env("COINGECKO_API_KEY"))
    sec_user_agent: str = field(default_factory=lambda: _env("SEC_USER_AGENT"))
    port: int = field(default_factory=lambda: int(_env("ATLAS_PORT", str(BRAND.get("port", 8765)))))
    db_path: Path = field(default_factory=lambda: Path(_env("ATLAS_DB_PATH", str(ROOT / "data" / "atlas.sqlite3"))))
    fmp_daily_limit: int = field(default_factory=lambda: int(_env("FMP_DAILY_LIMIT", "240")))


settings = Settings()
