"""STRAT: multi-leg options strategy analysis on the REAL chain.

Leg prices always come from the live (15-min delayed) chain on the server — never from the client. Entry is
mid or natural (buy at ask / sell at bid). Expiration payoff is exact piecewise-linear math; the "today" curve
and Greeks use Black-Scholes-Merton with each leg's own implied volatility, the Treasury rate at that maturity
and the dividend yield. Probability of profit is a lognormal MODEL estimate, not a forecast."""
from __future__ import annotations

import asyncio
import math
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

from ..core.models import DataUnavailable, NotFound, utcnow
from .blackscholes import greeks
from .tools import option_chain

NY = ZoneInfo("America/New_York")
MULT = {"call": 100, "put": 100, "stock": 1}
TEMPLATES = {
    "long_call": "Long call", "long_put": "Long put", "covered_call": "Covered call", "cash_secured_put": "Cash-secured put",
    "bull_call_spread": "Bull call spread (debit)", "bear_put_spread": "Bear put spread (debit)",
    "bull_put_spread": "Bull put spread (credit)", "bear_call_spread": "Bear call spread (credit)",
    "straddle": "Long straddle", "strangle": "Long strangle", "iron_condor": "Iron condor (short)",
    "butterfly": "Long call butterfly", "calendar": "Call calendar",
}


class StratError(ValueError):
    pass


# ================================================================== pure math (unit-tested)
def sgn(leg: dict) -> int:
    return 1 if leg["side"] == "buy" else -1


def intrinsic(kind: str, S: float, K: float | None) -> float:
    if kind == "stock":
        return S
    if kind == "call":
        return max(S - K, 0.0)
    return max(K - S, 0.0)


def entry_price(leg: dict, mode: str) -> tuple[float | None, str]:
    """Per-share price used for this leg: mid, or natural (buy at ask, sell at bid)."""
    bid, ask, last = leg.get("bid"), leg.get("ask"), leg.get("last")
    two_sided = bid is not None and ask is not None and bid > 0 and ask > 0 and ask >= bid
    if two_sided:
        if mode == "natural":
            return (ask if leg["side"] == "buy" else bid), "natural"
        return (bid + ask) / 2, "mid"
    if leg["kind"] == "stock" and last:
        return last, "last trade (no bid/ask)"
    return None, "no two-sided quote"


def net_cost(legs: list[dict]) -> float:
    """Total $ paid (+) or received (−) to open, using each leg's `price`."""
    return sum(sgn(l) * l["qty"] * MULT[l["kind"]] * l["price"] for l in legs)


def payoff_at_expiry(legs: list[dict], S: float) -> float:
    return sum(sgn(l) * l["qty"] * MULT[l["kind"]] * (intrinsic(l["kind"], S, l.get("strike")) - l["price"]) for l in legs)


def slope_up(legs: list[dict]) -> float:
    """dP/dS as S → ∞ (calls and stock contribute; puts are worthless up there)."""
    return sum(sgn(l) * l["qty"] * MULT[l["kind"]] for l in legs if l["kind"] in ("call", "stock"))


def expiry_stats(legs: list[dict]) -> dict:
    """Max profit/loss and breakevens for a single-expiration position (exact: payoff is piecewise linear)."""
    strikes = sorted({l["strike"] for l in legs if l["kind"] != "stock"})
    pts = [0.0] + strikes
    vals = [payoff_at_expiry(legs, s) for s in pts]
    up = slope_up(legs)
    hi = max(vals)
    lo = min(vals)
    max_profit = math.inf if up > 1e-9 else hi
    max_loss = -math.inf if up < -1e-9 else lo
    # breakevens: zero crossings between consecutive breakpoints, plus beyond the last strike
    bes = []
    for (s0, v0), (s1, v1) in zip(zip(pts, vals), zip(pts[1:], vals[1:])):
        if v0 == 0 and s0 > 0:
            bes.append(s0)
        elif v0 * v1 < 0:
            bes.append(s0 + (s1 - s0) * (-v0) / (v1 - v0))
    last_s, last_v = pts[-1], vals[-1]
    if last_v == 0 and last_s > 0:
        bes.append(last_s)
    if abs(up) > 1e-12 and last_v * up < 0:
        bes.append(last_s - last_v / up)
    bes = sorted({round(b, 6) for b in bes if b > 0})
    return {"max_profit": max_profit, "max_loss": max_loss, "breakevens": bes, "slope_up": up,
            "at_zero": vals[0]}


def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def lognormal_cdf(x: float, S: float, T: float, sigma: float, r: float, q: float) -> float:
    """P(S_T ≤ x) under geometric Brownian motion with drift r − q (risk-neutral) and volatility sigma."""
    if x <= 0:
        return 0.0
    if T <= 0 or sigma <= 0:
        return 1.0 if S <= x else 0.0
    mu = math.log(S) + (r - q - 0.5 * sigma * sigma) * T
    return _norm_cdf((math.log(x) - mu) / (sigma * math.sqrt(T)))


def prob_of_profit(legs: list[dict], S: float, T: float, sigma: float, r: float, q: float) -> float:
    """Probability mass of the price intervals where the expiration payoff is > 0."""
    st = expiry_stats(legs)
    edges = [0.0] + st["breakevens"] + [math.inf]
    p = 0.0
    for a, b in zip(edges, edges[1:]):
        mid = (a + b) / 2 if b != math.inf else (a * 1.5 + 1 if a else 1.0)
        if payoff_at_expiry(legs, mid) > 0:
            p += (1.0 if b == math.inf else lognormal_cdf(b, S, T, sigma, r, q)) - lognormal_cdf(a, S, T, sigma, r, q)
    return max(0.0, min(1.0, p))


def value_today(leg: dict, S: float, now: datetime) -> float | None:
    """Model value of one leg at underlying price S now (BSM with the leg's IV); stock = S."""
    if leg["kind"] == "stock":
        return S
    T = years_to(leg["expiry"], now)
    if T <= 0:
        return intrinsic(leg["kind"], S, leg["strike"])
    g = greeks(leg["kind"], S, leg["strike"], T, leg["r"], leg["iv"], leg.get("q", 0.0)) if leg.get("iv") and leg.get("r") is not None else None
    return g["price"] if g else None


def pnl_today(legs: list[dict], S: float, now: datetime) -> float | None:
    tot = 0.0
    for l in legs:
        v = value_today(l, S, now)
        if v is None:
            return None
        tot += sgn(l) * l["qty"] * MULT[l["kind"]] * (v - l["price"])
    return tot


def net_greeks(legs: list[dict], S: float, now: datetime) -> dict | None:
    out = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}
    for l in legs:
        m = sgn(l) * l["qty"] * MULT[l["kind"]]
        if l["kind"] == "stock":
            out["delta"] += m
            continue
        T = years_to(l["expiry"], now)
        g = greeks(l["kind"], S, l["strike"], T, l["r"], l["iv"], l.get("q", 0.0)) if l.get("iv") and l.get("r") is not None and T > 0 else None
        if g is None:
            return None
        for k in out:
            out[k] += m * g[k]
    return out


def years_to(expiry: str, now: datetime) -> float:
    exp_dt = datetime.combine(date.fromisoformat(expiry), dtime(16, 0), tzinfo=NY)
    return max((exp_dt - now).total_seconds(), 0) / (365 * 86400)


def price_grid(spot: float, strikes: list[float], n: int = 161, sigma: float | None = None, T: float | None = None) -> list[float]:
    """Chart x-range: ±2 standard deviations of the option-implied move to expiration (from the ATM IV), always
    covering every strike with some margin; ±25% of spot when no IV is available."""
    if sigma and T and sigma > 0 and T > 0:
        sd = sigma * math.sqrt(T)
        lo, hi = spot * math.exp(-2 * sd), spot * math.exp(2 * sd)
    else:
        lo, hi = spot * 0.75, spot * 1.25
    if strikes:
        span = max(strikes) - min(strikes)
        margin = max(span * 0.5, spot * 0.01)
        lo, hi = min(lo, min(strikes) - margin), max(hi, max(strikes) + margin)
    lo = max(lo, spot * 0.02)
    step = (hi - lo) / (n - 1)
    grid = sorted({round(lo + i * step, 4) for i in range(n)} | {float(k) for k in strikes} | {round(spot, 4)})
    return [g for g in grid if g > 0]


# ------------------------------------------------------------------ templates
def _nearest(strikes: list[float], x: float) -> int:
    return min(range(len(strikes)), key=lambda i: (abs(strikes[i] - x), strikes[i]))


def template_legs(name: str, spot: float, strikes: list[float], expiry: str, expiry2: str | None = None, width: int = 1) -> list[dict]:
    """Build legs from listed strikes: ATM = listed strike closest to spot; `width` = number of strike steps."""
    if name not in TEMPLATES:
        raise StratError(f"unknown template {name}")
    ks = sorted(strikes)
    if len(ks) < 2 * width + 3:
        raise StratError(f"only {len(ks)} strikes are listed for both calls and puts on {expiry} — pick another expiration")
    a = _nearest(ks, spot)
    above = next((i for i, k in enumerate(ks) if k > spot), len(ks) - 1)
    below = max((i for i, k in enumerate(ks) if k < spot), default=0)
    w = max(1, int(width))

    def k(i):
        return ks[max(0, min(len(ks) - 1, i))]

    near = [b - a for a, b in zip(ks, ks[1:]) if abs(a - spot) <= spot * 0.05] or [b - a for a, b in zip(ks, ks[1:])]
    step = sorted(near)[len(near) // 2]
    listed = set(ks)

    def sym_wing(center_lo: float, center_hi: float) -> float:
        """Smallest distance d ≥ width × step with both center_lo − d and center_hi + d listed (equal wings)."""
        d = w * step
        for _ in range(60):
            if round(center_lo - d, 6) in listed and round(center_hi + d, 6) in listed:
                return d
            d += step
        raise StratError("no symmetric wing strikes listed for this expiration")

    def leg(kind, side, strike=None, qty=1, exp=expiry):
        return {"kind": kind, "side": side, "qty": qty, "strike": strike, "expiry": None if kind == "stock" else exp}
    ks = [round(x, 6) for x in ks]
    listed = set(ks)
    ic_sp, ic_sc = k(below - (w - 1)), k(above + (w - 1))
    T = {
        "long_call": [leg("call", "buy", k(a))],
        "long_put": [leg("put", "buy", k(a))],
        "covered_call": [leg("stock", "buy", qty=100), leg("call", "sell", k(above + w - 1))],
        "cash_secured_put": [leg("put", "sell", k(below - w + 1))],
        "bull_call_spread": [leg("call", "buy", k(a)), leg("call", "sell", k(a + w))],
        "bear_put_spread": [leg("put", "buy", k(a)), leg("put", "sell", k(a - w))],
        "bull_put_spread": [leg("put", "sell", k(below)), leg("put", "buy", k(below - w))],
        "bear_call_spread": [leg("call", "sell", k(above)), leg("call", "buy", k(above + w))],
        "straddle": [leg("call", "buy", k(a)), leg("put", "buy", k(a))],
        "strangle": [leg("call", "buy", k(above + w - 1)), leg("put", "buy", k(below - w + 1))],
        "iron_condor": None,
        "butterfly": None,
        "calendar": [leg("call", "sell", k(a)), leg("call", "buy", k(a), exp=expiry2 or expiry)],
    }[name]
    if name == "iron_condor":
        d = sym_wing(ic_sp, ic_sc)
        T = [leg("put", "buy", round(ic_sp - d, 6)), leg("put", "sell", ic_sp), leg("call", "sell", ic_sc), leg("call", "buy", round(ic_sc + d, 6))]
    elif name == "butterfly":
        c = k(a)
        d = sym_wing(c, c)
        T = [leg("call", "buy", round(c - d, 6)), leg("call", "sell", c, qty=2), leg("call", "buy", round(c + d, 6))]
    if name == "calendar" and (not expiry2 or expiry2 <= expiry):
        raise StratError("a calendar needs a second, later expiration")
    return T


# ================================================================== data assembly
def _validate(legs: list[dict]) -> list[dict]:
    if not legs:
        raise StratError("add at least one leg")
    if len(legs) > 8:
        raise StratError("at most 8 legs")
    out = []
    for l in legs:
        kind = str(l.get("kind", "")).lower()
        side = str(l.get("side", "")).lower()
        if kind not in MULT or side not in ("buy", "sell"):
            raise StratError("each leg needs kind call/put/stock and side buy/sell")
        qty = float(l.get("qty") or 0)
        if qty <= 0 or qty != int(qty):
            raise StratError("leg quantities must be whole numbers > 0")
        if kind != "stock" and (not l.get("expiry") or l.get("strike") in (None, "")):
            raise StratError("option legs need an expiration and a strike")
        out.append({"kind": kind, "side": side, "qty": int(qty), "strike": float(l["strike"]) if kind != "stock" else None,
                    "expiry": l.get("expiry") if kind != "stock" else None})
    return out


async def priced_legs(symbol: str, legs: list[dict], mode: str) -> tuple[list[dict], dict]:
    """Attach real quotes (bid/ask/last/IV/contract) from the server-side chain to each leg."""
    legs = _validate(legs)
    exps = sorted({l["expiry"] for l in legs if l["kind"] != "stock"})
    chains = {}
    if exps:
        res = await asyncio.gather(*(option_chain(symbol, e) for e in exps), return_exceptions=True)
        for e, r in zip(exps, res):
            if isinstance(r, Exception):
                raise r if isinstance(r, DataUnavailable) else DataUnavailable(f"option chain {symbol} {e}", [{"provider": "Yahoo (yfinance)", "kind": "error", "reason": str(r)}])
            if r["expiration"] != e:
                raise DataUnavailable(f"option chain {symbol} {e}", [NotFound("Yahoo (yfinance)", f"{e} is not a listed expiration").as_attempt()])
            chains[e] = r
    ctx = next(iter(chains.values()), None)
    if ctx is None:
        ctx = await option_chain(symbol)
    spot, spot_meta = ctx["spot"], ctx["spot_meta"]
    q = ctx["model"]["q"]
    out = []
    for l in legs:
        if l["kind"] == "stock":
            from .paper import get_quotes
            pq = (await get_quotes([symbol])).get(symbol)
            l.update(bid=pq.bid if pq else None, ask=pq.ask if pq else None, last=pq.last if pq else None, iv=None, r=None, q=q,
                     contract=symbol, quote_time=pq.ba_time.isoformat() if pq and pq.ba_time else None,
                     source=pq.last_source if pq else None)
        else:
            ch = chains[l["expiry"]]
            row = next((r for r in ch["rows"] if abs(r["strike"] - l["strike"]) < 1e-9), None)
            c = row and row.get(l["kind"])
            if not c:
                raise StratError(f"{l['expiry']} {l['strike']:g} {l['kind']} is not listed")
            l.update(bid=c.get("bid"), ask=c.get("ask"), last=c.get("last"), iv=c.get("iv"), contract=c.get("contract"),
                     last_trade=c.get("last_trade"), r=ch["model"]["r"], q=q, oi=c.get("oi"), volume=c.get("volume"))
        p, basis = entry_price(l, mode)
        l["price"], l["price_basis"] = p, basis
        out.append(l)
    return out, {"spot": spot, "spot_meta": spot_meta, "chain_meta": ctx["meta"], "model": ctx["model"],
                 "expirations": ctx["expirations"], "chains": chains}


def leg_label(l: dict) -> str:
    if l["kind"] == "stock":
        return f"{l['side'].upper()} {l['qty']} sh"
    return f"{l['side'].upper()} {l['qty']} {l['expiry']} {l['strike']:g} {l['kind'].upper()}"


async def analyze(symbol: str, legs: list[dict], mode: str = "mid", now: datetime | None = None) -> dict:
    if mode not in ("mid", "natural"):
        raise StratError("entry must be mid or natural")
    now = now or utcnow()
    priced, ctx = await priced_legs(symbol, legs, mode)
    spot = ctx["spot"]
    missing = [leg_label(l) for l in priced if l["price"] is None]
    exps = sorted({l["expiry"] for l in priced if l["kind"] != "stock"})
    single = len(exps) <= 1
    strikes = [l["strike"] for l in priced if l["kind"] != "stock"]
    base = {"symbol": symbol, "mode": mode, "spot": spot, "spot_meta": ctx["spot_meta"], "chain_meta": ctx["chain_meta"],
            "model": {k: v for k, v in ctx["model"].items() if k != "T_years"}, "expirations": ctx["expirations"],
            "legs": [{k: v for k, v in l.items()} for l in priced], "single_expiry": single, "simulated": False,
            "labels": [leg_label(l) for l in priced]}
    if missing:
        return {**base, "error": f"No usable quote for: {', '.join(missing)} — results would be invented, so none are shown"}
    if spot is None:
        return {**base, "error": "No current price for the underlying"}
    cost = net_cost(priced)
    atm_leg = min((l for l in priced if l["kind"] != "stock" and l.get("iv")), key=lambda l: abs(l["strike"] - spot), default=None)
    last_exp = max(exps) if exps else None
    grid = price_grid(spot, strikes, sigma=atm_leg["iv"] if atm_leg else None, T=years_to(last_exp, now) if last_exp else None)
    today = [pnl_today(priced, s, now) for s in grid]
    out = {**base, "net": cost, "net_kind": "debit" if cost > 0 else "credit" if cost < 0 else "even",
           "grid": grid, "today": today if all(v is not None for v in today) else None,
           "today_na": None if all(v is not None for v in today) else "a leg has no usable implied volatility",
           "greeks": net_greeks(priced, spot, now)}
    if single:
        st = expiry_stats(priced)
        out.update(expiry_curve=[payoff_at_expiry(priced, s) for s in grid],
                   max_profit=None if st["max_profit"] == math.inf else st["max_profit"], max_profit_unlimited=st["max_profit"] == math.inf,
                   max_loss=None if st["max_loss"] == -math.inf else st["max_loss"], max_loss_unlimited=st["max_loss"] == -math.inf,
                   breakevens=st["breakevens"])
        exp = exps[0] if exps else None
        atm = min((l for l in priced if l["kind"] != "stock" and l.get("iv")), key=lambda l: abs(l["strike"] - spot), default=None)
        if exp and atm:
            T = years_to(exp, now)
            r = atm["r"] or 0.0
            out["pop"] = prob_of_profit(priced, spot, T, atm["iv"], r, atm.get("q", 0.0))
            out["pop_inputs"] = {"sigma": atm["iv"], "sigma_from": leg_label(atm), "T_years": T, "r": r, "q": atm.get("q", 0.0)}
        else:
            out["pop"], out["pop_na"] = None, "needs an option leg with implied volatility"
    else:
        out.update(expiry_curve=None, max_profit=None, max_loss=None, breakevens=None, pop=None,
                   multi_expiry_note="Legs expire on different dates (calendar/diagonal): there is no single expiration payoff, so only the "
                                     "'today' model curve is shown; max profit/loss and probability of profit aren't computed.")
    out["notes"] = ["Leg prices: live option chain (OPRA via Yahoo, delayed ≥15 min). Mid = (bid + ask) ÷ 2; natural = buy at ask, sell at bid.",
                    "Expiration payoff is exact. 'Today' curve and Greeks: Black-Scholes-Merton with each leg's implied volatility "
                    "(European exercise; US equity options are American).",
                    "Probability of profit: lognormal model with the implied volatility of the leg nearest the money — a model "
                    "estimate, not a forecast."]
    return out
