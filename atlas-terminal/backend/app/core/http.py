"""Shared async HTTP client and helpers that translate HTTP failures into provider errors."""
from __future__ import annotations

import time

import httpx

from .models import NotFound, ProviderDown, RateLimited, Unsupported, MissingKey

_client: httpx.AsyncClient | None = None
_key_rejected_until: dict[str, float] = {}
KEY_REJECT_COOLDOWN = 300


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=6.0),
            follow_redirects=True,
            headers={"Accept-Encoding": "gzip, deflate"},
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
        )
    return _client


def set_client(c: httpx.AsyncClient | None) -> None:
    """Tests inject a mocked client."""
    global _client
    _client = c


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def get(provider: str, url: str, *, params: dict | None = None, headers: dict | None = None,
              bucket=None, quota=None, not_found_on_404: bool = True,
              bucket_wait: float = 2.0, timeout: float | None = None) -> httpx.Response:
    """GET with rate limiting and error translation. Returns the response on 2xx."""
    if _key_rejected_until.get(provider, 0) > time.monotonic():
        raise MissingKey(provider, "API key rejected (401) — check .env (retrying in a few minutes)")
    if bucket is not None:
        await bucket.acquire(max_wait=bucket_wait)
    if quota is not None:
        await quota.consume()
    try:
        kw = {"timeout": httpx.Timeout(timeout, connect=10.0)} if timeout else {}
        r = await client().get(url, params=params, headers=headers, **kw)
    except httpx.TimeoutException:
        raise ProviderDown(provider, "request timed out")
    except httpx.HTTPError as e:
        raise ProviderDown(provider, f"network error: {type(e).__name__}")
    if r.status_code == 429:
        if bucket is not None:
            bucket.penalize(30)
        if quota is not None:
            await quota.exhaust()
        raise RateLimited(provider, "provider returned 429 Too Many Requests")
    if r.status_code in (401,):
        _key_rejected_until[provider] = time.monotonic() + KEY_REJECT_COOLDOWN
        raise MissingKey(provider, "API key rejected (401) — check .env")
    if r.status_code == 402 or r.status_code == 403:
        raise Unsupported(provider, f"endpoint not available on your plan ({r.status_code})")
    if r.status_code == 404 and not_found_on_404:
        raise NotFound(provider, "not found (404)")
    if r.status_code >= 400:
        raise ProviderDown(provider, f"HTTP {r.status_code}")
    return r
