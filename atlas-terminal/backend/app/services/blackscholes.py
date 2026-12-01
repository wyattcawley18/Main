"""Black-Scholes-Merton pricing and Greeks (European, continuous dividend yield). Pure functions."""
from __future__ import annotations

import math


def _n(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def _N(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def greeks(kind: str, S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0) -> dict | None:
    """kind 'call'|'put'. T in years, r/q/sigma as decimals.
    Returns price, delta, gamma, theta (per calendar day), vega (per 1 vol point), rho (per 1% rate)."""
    if not (S and K and T and sigma) or S <= 0 or K <= 0 or T <= 0 or sigma <= 0:
        return None
    sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / sq
    d2 = d1 - sq
    dq, dr = math.exp(-q * T), math.exp(-r * T)
    gamma = dq * _n(d1) / (S * sq)
    vega = S * dq * _n(d1) * math.sqrt(T) / 100
    common = -S * dq * _n(d1) * sigma / (2 * math.sqrt(T))
    if kind == "call":
        price = S * dq * _N(d1) - K * dr * _N(d2)
        delta = dq * _N(d1)
        theta = (common - r * K * dr * _N(d2) + q * S * dq * _N(d1)) / 365
        rho = K * T * dr * _N(d2) / 100
    else:
        price = K * dr * _N(-d2) - S * dq * _N(-d1)
        delta = dq * (_N(d1) - 1)
        theta = (common + r * K * dr * _N(-d2) - q * S * dq * _N(-d1)) / 365
        rho = -K * T * dr * _N(-d2) / 100
    return {"price": price, "delta": delta, "gamma": gamma, "theta": theta, "vega": vega, "rho": rho}
