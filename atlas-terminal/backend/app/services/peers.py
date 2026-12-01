"""CMP: peer comparison table. Peers: user-edited list > Finnhub > FMP. Metrics: Finnhub basic
financials (60/min free) + live quotes, so a 12-name table costs no FMP quota."""
from __future__ import annotations

import asyncio

from ..core.cache import TTL, fetch
from ..core.db import get_db
from ..core.models import DataUnavailable, Sourced
from ..providers.registry import P

METRICS = [
    # key, label, finnhub field, scale
    ("market_cap", "Mkt Cap", "marketCapitalization", 1e6),
    ("pe", "P/E TTM", "peTTM", 1),
    ("fwd_pe", "Fwd P/E", "forwardPE", 1),
    ("pb", "P/B", "pbQuarterly", 1),
    ("ps", "P/S TTM", "psTTM", 1),
    ("ev_ebitda", "EV/EBITDA", "evEbitdaTTM", 1),
    ("div_yield", "Div Yld %", "currentDividendYieldTTM", 1),
    ("rev_growth", "Rev Gr % TTM", "revenueGrowthTTMYoy", 1),
    ("rev_growth_3y", "Rev Gr % 3Y", "revenueGrowth3Y", 1),
    ("eps_growth", "EPS Gr % TTM", "epsGrowthTTMYoy", 1),
    ("gross_margin", "Gross Mgn %", "grossMarginTTM", 1),
    ("op_margin", "Op Mgn %", "operatingMarginTTM", 1),
    ("net_margin", "Net Mgn %", "netProfitMarginTTM", 1),
    ("roe", "ROE %", "roeTTM", 1),
    ("beta", "Beta", "beta", 1),
    ("ret_52w", "52W Ret %", "52WeekPriceReturnDaily", 1),
]
MAX_PEERS = 15


async def get_peers(symbol: str) -> tuple[list[str], str]:
    saved = await get_db().kv_get(f"peers:{symbol}")
    if saved:
        return saved, "user"
    try:
        s = await fetch(f"peers:{symbol}", TTL["fundamentals"], [
            ("Finnhub", lambda: P.finnhub.peers(symbol)),
            ("FMP", lambda: _fmp_peers(symbol)),
        ], f"peers {symbol}")
        return list(s.data)[:MAX_PEERS], s.meta.source
    except DataUnavailable:
        return [], "none"


async def _fmp_peers(symbol: str) -> Sourced:
    s = await P.fmp.peers(symbol)
    return Sourced([r["symbol"] for r in s.data if r.get("symbol") and r["symbol"] != symbol], s.meta)


async def set_peers(symbol: str, peers: list[str]) -> None:
    await get_db().kv_set(f"peers:{symbol}", [p for p in dict.fromkeys(peers) if p != symbol][:MAX_PEERS])


async def reset_peers(symbol: str) -> None:
    await get_db().execute("DELETE FROM kv WHERE k=?", (f"peers:{symbol}",))


async def _metric(sym: str):
    try:
        return await fetch(f"fh:metric:{sym}", TTL["metrics"], [("Finnhub", lambda: P.finnhub.metrics(sym))], f"metrics {sym}")
    except DataUnavailable as e:
        return e


_pending: dict[str, asyncio.Task] = {}


def _metric_task(sym: str) -> asyncio.Task:
    t = _pending.get(sym)
    if t is None or t.done():
        t = asyncio.create_task(_metric_slow(sym))
        _pending[sym] = t
    return t


async def _metric_slow(sym: str):
    # Free tier is 60 calls/min: wait our turn instead of failing, then cache for 6h.
    for _ in range(6):
        res = await _metric(sym)
        if isinstance(res, DataUnavailable) and any(a["kind"] == "rate_limited" for a in res.attempts):
            await asyncio.sleep(3)
            continue
        return res
    return res


async def compare(symbol: str, wait: float = 1.5) -> dict:
    """Returns within ~`wait` seconds. Peers whose metrics are still being fetched (rate limit)
    come back with pending=True; the UI polls until complete."""
    peers, peer_src = await get_peers(symbol)
    syms = [symbol] + [p for p in peers if p != symbol]
    tasks = [_metric_task(s) for s in syms]
    await asyncio.wait(tasks, timeout=wait)
    quotes: dict = {}  # prices come from the live quote stream in the UI
    metrics = [t.result() if t.done() else None for t in tasks]
    rows = []
    for s, m in zip(syms, metrics):
        if m is None:
            rows.append({"symbol": s, "is_base": s == symbol, "quote": quotes.get(s) or {}, "pending": True, "values": {},
                         "meta": None, "error": None})
            continue
        q = quotes.get(s) or {}
        row = {"symbol": s, "is_base": s == symbol, "quote": q,
               "meta": m.meta.to_dict() if isinstance(m, Sourced) else None,
               "error": m.reason if isinstance(m, DataUnavailable) else None, "values": {}}
        if isinstance(m, Sourced):
            for key, _label, field, scale in METRICS:
                v = m.data.get(field)
                row["values"][key] = None if v is None else v * scale
        rows.append(row)
    return {"symbol": symbol, "peer_source": peer_src, "pending": any(r.get("pending") for r in rows), "columns": [{"key": k, "label": l, "field": f} for k, l, f, _ in METRICS], "rows": rows}
