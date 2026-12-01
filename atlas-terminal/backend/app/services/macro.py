"""MACRO: one-screen US macro dashboard from FRED. Each tile: latest value + date, change vs prior observation,
year-over-year, a sparkline of real observations, and the next scheduled release (FRED release calendar, key needed)."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from ..core.cache import fetch
from ..core.models import DataUnavailable, MissingKey
from ..providers.registry import P
from .monitors import eco_series

# (series id, title, display) ; display: "level" | "yoy" (index series: the YoY % is the headline) | "change" (headline = change vs prior)
# Rates, spreads and other series already in % (or points) compare with a year ago as a difference, not a % change.
DIFF_YOY = {"T5YIE", "T10YIE", "UNRATE", "A191RL1Q225SBEA", "DFF", "DGS2", "DGS10", "T10Y2Y", "T10Y3M", "MORTGAGE30US",
            "BAMLH0A0HYM2", "VIXCLS"}
GROUPS = [
    ("Inflation", [("CPIAUCSL", "CPI", "yoy"), ("CPILFESL", "Core CPI", "yoy"), ("PCEPI", "PCE prices", "yoy"),
                   ("PCEPILFE", "Core PCE prices", "yoy"), ("T5YIE", "5Y breakeven", "level"), ("T10YIE", "10Y breakeven", "level")]),
    ("Labor", [("PAYEMS", "Nonfarm payrolls (k, m/m)", "change"), ("UNRATE", "Unemployment rate", "level"),
               ("ICSA", "Initial claims", "level"), ("JTSJOL", "Job openings (JOLTS, k)", "level"),
               ("CES0500000003", "Avg hourly earnings", "yoy")]),
    ("Growth", [("A191RL1Q225SBEA", "Real GDP (q/q SAAR %)", "level"), ("GDPC1", "Real GDP (level)", "yoy"),
                ("INDPRO", "Industrial production", "yoy"), ("RSAFS", "Retail sales", "yoy"), ("HOUST", "Housing starts (k, SAAR)", "level")]),
    ("Rates & money", [("DFF", "Fed funds (effective)", "level"), ("DGS2", "2Y Treasury", "level"), ("DGS10", "10Y Treasury", "level"),
                       ("T10Y2Y", "2s10s spread", "level"), ("T10Y3M", "3m10y spread", "level"), ("MORTGAGE30US", "30Y mortgage", "level"),
                       ("M2SL", "M2 money stock ($bn)", "yoy"), ("WALCL", "Fed balance sheet ($m)", "yoy")]),
    ("Stress & sentiment", [("BAMLH0A0HYM2", "High-yield OAS", "level"), ("VIXCLS", "VIX", "level"),
                            ("UMCSENT", "Consumer sentiment", "level"), ("DTWEXBGS", "Broad dollar index", "level")]),
]
SPARK_POINTS = 104
SPARK_YEARS = 2


def spark(obs: list[dict], years: int = SPARK_YEARS, points: int = SPARK_POINTS) -> dict:
    """Real observations from the last `years`, thinned (never interpolated) to at most `points` for drawing."""
    if not obs:
        return {"points": [], "of": 0}
    cutoff = (date.fromisoformat(obs[-1]["date"]) - timedelta(days=int(365.25 * years))).isoformat()
    win = [o for o in obs if o["date"] >= cutoff]
    if len(win) <= points:
        pts = win
    else:
        step = len(win) / points
        idx = sorted({int(i * step) for i in range(points)} | {len(win) - 1})
        pts = [win[i] for i in idx]
    return {"points": [[o["date"], o["value"]] for o in pts], "of": len(win)}


async def next_release(series_id: str) -> dict:
    try:
        rel = await fetch(f"fred:serrel:{series_id}", 7 * 86400, [("FRED", lambda: P.fred.series_release(series_id))], "series release")
        rid = rel.data["id"]
        today = date.today().isoformat()
        sch = await fetch(f"fred:relsched:{rid}:{today}", 12 * 3600, [("FRED", lambda: P.fred.release_schedule(rid, today))], "release schedule")
    except DataUnavailable as e:
        missing_key = any(a.get("kind") == MissingKey.kind for a in e.attempts) if e.attempts else False
        return {"date": None, "why": "needs FRED_API_KEY (free) for the release calendar" if missing_key else e.reason}
    nxt = next((d for d in sch.data if d >= date.today().isoformat()), None)
    return {"date": nxt, "release": rel.data.get("name"), "release_id": rid,
            "why": None if nxt else "FRED lists no upcoming date for this release yet"}


async def tile(series_id: str, title: str, display: str) -> dict:
    try:
        s = await eco_series(series_id, 10)
    except DataUnavailable as e:
        return {"id": series_id, "title": title, "display": display, "error": {"reason": e.reason, "attempts": e.attempts}}
    nr = await next_release(series_id)
    info = s.get("info") or {}
    return {"id": series_id, "title": title, "display": display, "last": s["last"], "prev": s["prev"], "year_ago": s["year_ago"],
            "chg": s["chg"], "yoy_mode": "diff" if series_id in DIFF_YOY else "pct",
            "yoy_pct": None if series_id in DIFF_YOY else s["yoy_pct"],
            "yoy_diff": (s["last"]["value"] - s["year_ago"]["value"]) if series_id in DIFF_YOY and s["year_ago"] else None,
            "units": info.get("units_short") or info.get("units"),
            "frequency": info.get("frequency_short") or info.get("frequency"), "spark": spark(s["observations"]),
            "next_release": nr, "meta": s["meta"]}


async def dashboard() -> dict:
    flat = [(g, sid, t, d) for g, items in GROUPS for sid, t, d in items]
    sem = asyncio.Semaphore(6)

    async def one(sid, t, d):
        async with sem:
            return await tile(sid, t, d)
    tiles = await asyncio.gather(*(one(sid, t, d) for _, sid, t, d in flat))
    by_group: dict[str, list] = {}
    for (g, *_), tl in zip(flat, tiles):
        by_group.setdefault(g, []).append(tl)
    return {"groups": [{"group": g, "tiles": by_group[g]} for g, _ in GROUPS], "fred_key": bool(P.fred.key),
            "notes": ["Values are as published by FRED (latest vintage). Change = latest − prior observation; YoY = vs the observation "
                      "about one year earlier (computed).",
                      "Sparkline: real observations from the last 2 years (thinned for drawing, never interpolated)."]}
