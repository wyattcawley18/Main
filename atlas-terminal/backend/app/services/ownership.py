"""OWN: insider transactions with a net buy/sell summary (Finnhub, from SEC Forms 3/4/5) and top
institutional holders (13F-derived, via Yahoo; institutional ownership is not on the free FMP/Finnhub plans)."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from ..core.cache import TTL, fetch
from ..core.models import DataUnavailable, Sourced
from ..providers.registry import P

CODES = {"P": "Open-market buy", "S": "Open-market sale", "A": "Grant/award", "M": "Option exercise",
         "F": "Tax withholding", "G": "Gift", "D": "Disposition to issuer", "C": "Conversion", "X": "Option exercise",
         "J": "Other", "W": "Will/inheritance", "I": "Discretionary"}


async def _safe(c):
    try:
        return await c
    except DataUnavailable as e:
        return e


def summarize(rows: list[dict], months: int) -> dict:
    cutoff = (date.today() - timedelta(days=int(months * 30.44))).isoformat()
    buys = [r for r in rows if r.get("transactionCode") == "P" and (r.get("transactionDate") or "") >= cutoff]
    sells = [r for r in rows if r.get("transactionCode") == "S" and (r.get("transactionDate") or "") >= cutoff]

    def val(rs):
        tot = 0.0
        for r in rs:
            if r.get("transactionPrice") and r.get("change"):
                tot += abs(r["change"]) * r["transactionPrice"]
        return tot

    bs, ss = sum(abs(r.get("change") or 0) for r in buys), sum(abs(r.get("change") or 0) for r in sells)
    return {"months": months, "buy_count": len(buys), "sell_count": len(sells), "buy_shares": bs, "sell_shares": ss,
            "net_shares": bs - ss, "buy_value": val(buys), "sell_value": val(sells), "net_value": val(buys) - val(sells),
            "insiders_buying": len({r.get("name") for r in buys}), "insiders_selling": len({r.get("name") for r in sells})}


async def ownership(symbol: str) -> dict:
    ins, hold = await asyncio.gather(
        _safe(fetch(f"fh:insider:{symbol}", TTL["ownership"], [("Finnhub", lambda: P.finnhub.insider_transactions(symbol))], "insider transactions")),
        _safe(fetch(f"yh:holders:{symbol}", TTL["ownership"], [("Yahoo (yfinance)", lambda: P.yahoo.holders(symbol))], "institutional holders")),
    )
    if isinstance(ins, DataUnavailable) and isinstance(hold, DataUnavailable):
        raise DataUnavailable(f"ownership {symbol}", ins.attempts + hold.attempts)
    out: dict = {"symbol": symbol}
    if isinstance(ins, Sourced):
        rows = sorted(ins.data, key=lambda r: (r.get("transactionDate") or "", r.get("filingDate") or ""), reverse=True)
        for r in rows:
            r["code_desc"] = CODES.get(r.get("transactionCode") or "", r.get("transactionCode"))
            r["value"] = abs(r["change"]) * r["transactionPrice"] if r.get("change") and r.get("transactionPrice") else None
        out["insiders"] = {"rows": rows, "meta": ins.meta.to_dict(), "summary": [summarize(rows, m) for m in (3, 6, 12)]}
    else:
        out["insiders"] = {"error": {"reason": ins.reason, "attempts": ins.attempts}}
    out["holders"] = hold.to_dict() if isinstance(hold, Sourced) else {"error": {"reason": hold.reason, "attempts": hold.attempts}}
    return out
