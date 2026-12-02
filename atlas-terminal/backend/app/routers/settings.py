"""Phase F: UI settings (SET) stored server-side so every window (browser tab or Edge app window) shares them,
plus the optional brand logo from atlas.config.json."""
from __future__ import annotations

import re
from zoneinfo import available_timezones

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

from ..config import BRAND, ROOT
from ..core.db import get_db

router = APIRouter(prefix="/api")

THEMES = ("amber", "green", "contrast", "light")
DENSITIES = ("compact", "normal", "comfortable")
NUMBER_FORMATS = ("en-US", "de-DE", "fr-FR", "en-IN", "plain")
DEFAULTS = {"theme": "amber", "fontSize": 12, "density": "normal", "defaultLayout": None, "decimals": 2, "timeZone": "local",
            "numberFormat": "en-US", "aliases": []}
ALIAS_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,15}$")
LOGO_TYPES = {".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def validate(s: dict) -> dict:
    out = dict(DEFAULTS)
    for k in DEFAULTS:
        if k in s and s[k] is not None:
            out[k] = s[k]
    if out["theme"] not in THEMES:
        raise ValueError(f"theme must be one of {', '.join(THEMES)}")
    if out["density"] not in DENSITIES:
        raise ValueError(f"density must be one of {', '.join(DENSITIES)}")
    if out["numberFormat"] not in NUMBER_FORMATS:
        raise ValueError(f"number format must be one of {', '.join(NUMBER_FORMATS)}")
    try:
        out["fontSize"] = int(out["fontSize"])
        out["decimals"] = int(out["decimals"])
    except (TypeError, ValueError):
        raise ValueError("font size and decimals must be whole numbers")
    if not 10 <= out["fontSize"] <= 18:
        raise ValueError("font size must be between 10 and 18 px")
    if not 0 <= out["decimals"] <= 6:
        raise ValueError("decimals must be between 0 and 6")
    if out["timeZone"] != "local" and out["timeZone"] not in available_timezones():
        raise ValueError(f"unknown time zone {out['timeZone']}")
    if out["defaultLayout"] is not None:
        out["defaultLayout"] = str(out["defaultLayout"])[:60] or None
    aliases, seen = [], set()
    for a in out["aliases"] or []:
        name = str(a.get("name", "")).upper().strip()
        kind = a.get("kind")
        value = str(a.get("value", "")).strip()
        if not ALIAS_RE.match(name):
            raise ValueError(f"alias '{name}': 2–16 letters/digits, starting with a letter")
        if kind not in ("layout", "command"):
            raise ValueError(f"alias {name}: kind must be layout or command")
        if not value:
            raise ValueError(f"alias {name}: needs a layout name or command(s)")
        if name in seen:
            raise ValueError(f"alias {name} is defined twice")
        seen.add(name)
        aliases.append({"name": name, "kind": kind, "value": value[:300]})
    out["aliases"] = aliases[:100]
    return out


@router.get("/settings")
async def get_settings():
    saved = await get_db().kv_get("ui:settings", {}) or {}
    try:
        return {"settings": validate(saved), "defaults": DEFAULTS}
    except ValueError:
        return {"settings": dict(DEFAULTS), "defaults": DEFAULTS}


@router.put("/settings")
async def put_settings(body: dict):
    s = validate(body)
    await get_db().kv_set("ui:settings", s)
    return {"settings": s}


@router.get("/brand/logo", include_in_schema=False)
async def brand_logo():
    rel = BRAND.get("logo")
    if not rel:
        return JSONResponse(status_code=404, content={"error": {"reason": "no logo set in atlas.config.json"}})
    p = (ROOT / str(rel)).resolve()
    if ROOT.resolve() not in p.parents or not p.is_file() or p.suffix.lower() not in LOGO_TYPES:
        return JSONResponse(status_code=404, content={"error": {"reason": "logo must be an image file inside the app folder (png, svg, ico, jpg, webp)"}})
    return FileResponse(p, media_type=LOGO_TYPES[p.suffix.lower()])
