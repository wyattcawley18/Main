"""Shared data envelope: every value served to the UI carries where it came from and how fresh it is."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Literal

Freshness = Literal["REAL-TIME", "DELAYED", "END-OF-DAY"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class Meta:
    source: str                      # provider display name, e.g. "Finnhub"
    fetched_at: str                  # when we pulled it from the provider (ISO, UTC)
    freshness: Freshness = "END-OF-DAY"
    as_of: str | None = None         # timestamp of the data itself (last trade, period end, ...)
    delay_min: int | None = None     # for DELAYED
    cached: bool = False
    stale: bool = False              # served from cache after the live provider failed
    note: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}

    def with_(self, **kw: Any) -> "Meta":
        return replace(self, **kw)


@dataclass
class Sourced:
    data: Any
    meta: Meta

    def to_dict(self) -> dict:
        return {"data": self.data, "meta": self.meta.to_dict()}


def field_value(value: Any, meta: Meta | None, reason: str | None = None) -> dict:
    """A single attributed value. value None => N/A with a reason."""
    if value is None:
        return {"v": None, "na": reason or "Not provided by source", **({"src": meta.source} if meta else {})}
    out = {"v": value}
    if meta:
        out.update({"src": meta.source, "t": meta.as_of or meta.fetched_at, "fr": meta.freshness})
        if meta.delay_min is not None:
            out["dm"] = meta.delay_min
    return out


# ---------------------------------------------------------------- errors
class ProviderError(Exception):
    kind = "error"

    def __init__(self, provider: str, reason: str):
        super().__init__(f"{provider}: {reason}")
        self.provider = provider
        self.reason = reason

    def as_attempt(self) -> dict:
        return {"provider": self.provider, "kind": self.kind, "reason": self.reason}


class NotFound(ProviderError):
    kind = "not_found"


class Unsupported(ProviderError):
    """Provider can't serve this (premium endpoint, asset class not covered...)."""
    kind = "unsupported"


class MissingKey(ProviderError):
    kind = "missing_key"


class RateLimited(ProviderError):
    kind = "rate_limited"


class ProviderDown(ProviderError):
    kind = "unavailable"


@dataclass
class DataUnavailable(Exception):
    """Every provider in the chain failed. Carries the per-provider reasons for the UI."""
    what: str
    attempts: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        seen, uniq = set(), []
        for a in self.attempts:
            k = (a.get("provider"), a.get("reason"))
            if k not in seen:
                seen.add(k)
                uniq.append(a)
        self.attempts = uniq

    @property
    def status(self) -> int:
        kinds = {a["kind"] for a in self.attempts}
        if kinds and kinds <= {"not_found", "unsupported", "missing_key"} and "not_found" in kinds:
            return 404
        return 503

    @property
    def reason(self) -> str:
        if not self.attempts:
            return f"{self.what}: no provider configured"
        return "; ".join(f"{a['provider']}: {a['reason']}" for a in self.attempts)
