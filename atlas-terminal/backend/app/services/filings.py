"""FIL: SEC filings list and in-panel document viewer (proxied: SEC requires a User-Agent and
blocks cross-origin browser requests)."""
from __future__ import annotations

import re

from ..core.cache import TTL, fetch
from ..providers.registry import P
from .secmap import cik_for

MAX_DOC_BYTES = 15 * 1024 * 1024


async def filings(symbol: str) -> dict:
    cik = await cik_for(symbol)
    s = await fetch(f"sec:filings:{cik}", TTL["filings"], [("SEC EDGAR", lambda: P.sec.filings(cik))], f"filings {symbol}")
    forms = sorted({f["form"] for f in s.data["filings"] if f.get("form")})
    return {"symbol": symbol, **s.data, "forms": forms, "meta": s.meta.to_dict()}


async def document(url: str) -> tuple[bytes, str]:
    body, ctype = await P.sec.document(url)
    if len(body) > MAX_DOC_BYTES:
        body = body[:MAX_DOC_BYTES]
    if "html" in ctype or url.lower().endswith((".htm", ".html")):
        base = url.rsplit("/", 1)[0] + "/"
        text = body.decode("utf-8", errors="replace")
        # drop scripts; resolve relative links/images against SEC; dark-friendly default styling
        text = re.sub(r"<script\b.*?</script>", "", text, flags=re.I | re.S)
        inject = (f'<base href="{base}" target="_blank">'
                  '<style>html{background:#fff;color:#000}body{margin:12px;font-family:Georgia,serif}</style>')
        if re.search(r"<head[^>]*>", text, flags=re.I):
            text = re.sub(r"(<head[^>]*>)", r"\1" + inject, text, count=1, flags=re.I)
        else:
            text = inject + text
        return text.encode("utf-8"), "text/html; charset=utf-8"
    if ctype.startswith("text/plain") or url.lower().endswith(".txt"):
        return body, "text/plain; charset=utf-8"
    return body, ctype
