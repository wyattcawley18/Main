"""Provider health for the status lights in the top bar."""
from __future__ import annotations

import time

_state: dict[str, dict] = {}


def _slot(provider: str) -> dict:
    return _state.setdefault(provider, {"ok_at": None, "err_at": None, "last_error": None, "ok": 0, "errors": 0})


def record_ok(provider: str) -> None:
    s = _slot(provider)
    s["ok_at"] = time.time()
    s["ok"] += 1


def record_error(provider: str, err: Exception) -> None:
    s = _slot(provider)
    s["err_at"] = time.time()
    s["errors"] += 1
    s["last_error"] = getattr(err, "reason", None) or str(err)[:200]
    s["last_kind"] = getattr(err, "kind", "error")


def snapshot() -> dict[str, dict]:
    out = {}
    for name, s in _state.items():
        if s["ok_at"] and (not s["err_at"] or s["ok_at"] >= s["err_at"]):
            light = "green"
        elif s["err_at"] and s.get("last_kind") in ("rate_limited", "not_found", "unsupported"):
            light = "amber"
        elif s["err_at"]:
            light = "red"
        else:
            light = "grey"
        out[name] = {**s, "light": light}
    return out


def reset() -> None:
    _state.clear()
