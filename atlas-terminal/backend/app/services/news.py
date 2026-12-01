"""NEWS: ticker news (Finnhub company news, last 14 days) or top market headlines."""
from __future__ import annotations

from datetime import datetime, timezone

from ..core.cache import TTL, fetch
from ..core.models import iso
from ..providers.registry import P


def _norm(items: list[dict]) -> list[dict]:
    out = []
    seen = set()
    for n in items:
        key = (n.get("headline") or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        ts = n.get("datetime")
        out.append({
            "id": n.get("id"),
            "time": iso(datetime.fromtimestamp(ts, tz=timezone.utc)) if ts else None,
            "headline": n.get("headline"),
            "source": n.get("source"),
            "summary": n.get("summary") or None,
            "url": n.get("url"),
            "related": n.get("related") or None,
            "category": n.get("category"),
        })
    out.sort(key=lambda x: x["time"] or "", reverse=True)
    return out


async def news(symbol: str | None) -> dict:
    if symbol:
        s = await fetch(f"news:{symbol}", TTL["news"], [("Finnhub", lambda: P.finnhub.company_news(symbol, 14))], f"news {symbol}", swr=600)
    else:
        s = await fetch("news:market", TTL["news"], [("Finnhub", lambda: P.finnhub.market_news("general"))], "market news", swr=600)
    return {"symbol": symbol, "items": _norm(s.data)[:300], "meta": s.meta.to_dict()}
