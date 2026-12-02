"""BACKTEST: daily-bar backtests on real price history. SIMULATED.

Signals are computed from the close of day t and executed at the OPEN of day t+1 (no look-ahead), with slippage and
commission in basis points. Prices: split-adjusted (dividends excluded) unless "adjusted" is chosen, in which case
OHLC are scaled by Yahoo's dividend-adjusted close (total return). The ticker list is today's — survivorship bias."""
from __future__ import annotations

import asyncio
import math
import statistics
from datetime import date

from ..core.cache import TTL, fetch
from ..core.models import DataUnavailable, NotFound
from ..providers.registry import P
from .history import get_history

STRATEGIES = {
    "buy_hold": "Buy and hold", "sma_cross": "SMA crossover", "ema_cross": "EMA crossover", "rsi": "RSI mean reversion",
    "bollinger": "Bollinger breakout", "momentum": "12-1 momentum rotation", "rebalance": "Periodic rebalancing",
}
MULTI = {"momentum", "rebalance"}
WARNINGS = [
    "SIMULATED — past performance does not guarantee future results.",
    "Survivorship bias: tickers are chosen today, so companies that were delisted or went bankrupt are missing.",
    "Signals use the close of each day; trades execute at the next day's open with the slippage and commission you set. "
    "No partial fills, borrow costs, margin interest or taxes.",
]


class BacktestError(ValueError):
    pass


# ================================================================== indicators (pure)
def sma(x: list[float], n: int) -> list[float | None]:
    out, s = [], 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def ema(x: list[float], n: int) -> list[float | None]:
    out: list[float | None] = []
    k = 2 / (n + 1)
    e = None
    for i, v in enumerate(x):
        if i < n - 1:
            out.append(None)
            continue
        e = sum(x[i - n + 1:i + 1]) / n if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def rsi(x: list[float], n: int = 14) -> list[float | None]:
    """Wilder's RSI."""
    out: list[float | None] = [None] * len(x)
    if len(x) <= n:
        return out
    gains = [max(x[i] - x[i - 1], 0) for i in range(1, n + 1)]
    losses = [max(x[i - 1] - x[i], 0) for i in range(1, n + 1)]
    ag, al = sum(gains) / n, sum(losses) / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(x)):
        ch = x[i] - x[i - 1]
        ag = (ag * (n - 1) + max(ch, 0)) / n
        al = (al * (n - 1) + max(-ch, 0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def bollinger(x: list[float], n: int = 20, k: float = 2.0) -> tuple[list, list, list]:
    mid = sma(x, n)
    up, lo = [], []
    for i in range(len(x)):
        if mid[i] is None:
            up.append(None)
            lo.append(None)
            continue
        sd = statistics.pstdev(x[i - n + 1:i + 1])
        up.append(mid[i] + k * sd)
        lo.append(mid[i] - k * sd)
    return mid, up, lo


# ================================================================== signals (pure): target weights decided at each close
def single_signals(strategy: str, closes: list[float], params: dict, long_short: bool) -> list[int | None]:
    """Per day t: desired position (+1/0/−1) after the close of t, or None for 'no change'."""
    n = len(closes)
    out: list[int | None] = [None] * n
    neg = -1 if long_short else 0
    if strategy == "buy_hold":
        out[0] = 1
        return out
    if strategy in ("sma_cross", "ema_cross"):
        f, s = int(params.get("fast", 50)), int(params.get("slow", 200))
        if not 1 <= f < s:
            raise BacktestError("fast period must be smaller than slow period")
        fn = sma if strategy == "sma_cross" else ema
        a, b = fn(closes, f), fn(closes, s)
        state = None
        for t in range(n):
            if a[t] is None or b[t] is None:
                continue
            new = 1 if a[t] > b[t] else neg
            if new != state:
                out[t] = new
                state = new
        return out
    if strategy == "rsi":
        p, lo, hi = int(params.get("period", 14)), float(params.get("lower", 30)), float(params.get("upper", 70))
        ex = float(params.get("exit", 50))
        if not lo < ex < hi:
            raise BacktestError("RSI thresholds must satisfy lower < exit < upper")
        r = rsi(closes, p)
        state = 0
        for t in range(n):
            if r[t] is None:
                continue
            new = state
            if state == 0:
                if r[t] < lo:
                    new = 1
                elif long_short and r[t] > hi:
                    new = -1
            elif state == 1 and r[t] > ex:
                new = 0
            elif state == -1 and r[t] < ex:
                new = 0
            if new != state:
                out[t] = new
                state = new
        return out
    if strategy == "bollinger":
        p, k = int(params.get("period", 20)), float(params.get("k", 2.0))
        mid, up, lo = bollinger(closes, p, k)
        state = 0
        for t in range(n):
            if mid[t] is None:
                continue
            c = closes[t]
            new = state
            if state == 0:
                if c > up[t]:
                    new = 1
                elif long_short and c < lo[t]:
                    new = -1
            elif state == 1 and c < mid[t]:
                new = 0
            elif state == -1 and c > mid[t]:
                new = 0
            if new != state:
                out[t] = new
                state = new
        return out
    raise BacktestError(f"unknown strategy {strategy}")


def period_end(dates: list[str], t: int, freq: str) -> bool:
    if t + 1 >= len(dates):
        return False
    a, b = date.fromisoformat(dates[t]), date.fromisoformat(dates[t + 1])
    if freq == "monthly":
        return a.month != b.month
    if freq == "quarterly":
        return (a.month - 1) // 3 != (b.month - 1) // 3 or a.year != b.year
    if freq == "annual":
        return a.year != b.year
    raise BacktestError("rebalance frequency must be monthly, quarterly or annual")


def multi_signals(strategy: str, dates: list[str], closes: dict[str, list[float]], params: dict, long_short: bool) -> list[dict | None]:
    n = len(dates)
    out: list[dict | None] = [None] * n
    syms = list(closes)
    if strategy == "rebalance":
        w = {s: float((params.get("weights") or {}).get(s, 0)) for s in syms}
        tot = sum(abs(v) for v in w.values())
        if tot <= 0:
            raise BacktestError("give each ticker a weight")
        w = {s: v / tot for s, v in w.items()}
        freq = params.get("freq", "quarterly")
        for t in range(n):
            if t == 0 or period_end(dates, t, freq):
                out[t] = dict(w)
        return out
    if strategy == "momentum":
        lb, skip, top = int(params.get("lookback", 252)), int(params.get("skip", 21)), int(params.get("top_n", 1))
        if not 0 < skip < lb:
            raise BacktestError("skip must be between 0 and the lookback")
        if not 1 <= top <= len(syms):
            raise BacktestError("top N must be between 1 and the number of tickers")
        for t in range(n):
            if t < lb or not period_end(dates, t, "monthly"):
                continue
            score = {s: closes[s][t - skip] / closes[s][t - lb] - 1 for s in syms}
            ranked = sorted(syms, key=lambda s: -score[s])
            tgt = {s: 0.0 for s in syms}
            for s in ranked[:top]:
                tgt[s] = 1 / top
            if long_short and len(syms) >= 2 * top:
                for s in ranked[-top:]:
                    tgt[s] = -1 / top
            out[t] = tgt
        return out
    raise BacktestError(f"unknown strategy {strategy}")


# ================================================================== simulation (pure)
def simulate(dates: list[str], opens: dict[str, list[float]], closes: dict[str, list[float]], targets: list[dict | None],
             capital: float, commission_bps: float, slippage_bps: float, sizing: dict, start_index: int = 0) -> dict:
    """targets[t] (decided at close t) are executed at opens[t+1]. Returns the daily equity curve, trades and exposure."""
    syms = list(closes)
    cash = float(capital)
    shares = {s: 0 for s in syms}
    open_trades: dict[str, dict] = {}
    trades: list[dict] = []
    curve: list[tuple[str, float]] = []
    exposed_days = 0
    pending: dict | None = None
    comm, slip = commission_bps / 1e4, slippage_bps / 1e4
    kind, value = sizing.get("kind", "all_in"), float(sizing.get("value") or 0)

    def close_trade(s, d, px, qty_closed):
        tr = open_trades[s]
        pnl = (px - tr["entry_price"]) * qty_closed * (1 if tr["side"] == "long" else -1)
        tr["pnl"] += pnl - tr.pop("_pending_cost", 0.0)
        tr["closed_qty"] += qty_closed

    for t in range(start_index, len(dates)):
        d = dates[t]
        if pending is not None:
            eq_open = cash + sum(shares[s] * opens[s][t] for s in syms)
            if kind == "fixed":
                base = min(value, max(eq_open, 0))
            elif kind == "pct":
                base = max(eq_open, 0) * value / 100
            else:
                base = max(eq_open, 0)
            desired = {s: int(math.floor(abs(pending.get(s, 0.0)) * base / opens[s][t])) * (1 if pending.get(s, 0.0) >= 0 else -1)
                       for s in syms if s in pending}
            order = sorted(desired, key=lambda s: desired[s] - shares[s])          # sells first, then buys
            for s in order:
                diff = desired[s] - shares[s]
                if diff == 0:
                    continue
                px = opens[s][t] * (1 + slip if diff > 0 else 1 - slip)
                if diff > 0 and shares[s] >= 0:       # buying (long side): don't let costs push cash below zero
                    afford = math.floor(max(cash, 0) / (px * (1 + comm))) if px > 0 else 0
                    if diff > afford and pending.get(s, 0) > 0:
                        diff = afford
                        if diff == 0:
                            continue
                fee = abs(diff) * px * comm
                cash -= diff * px + fee
                before = shares[s]
                after = before + diff
                # trade bookkeeping
                if before != 0 and (after == 0 or (before > 0) != (after > 0) or abs(after) < abs(before)):
                    closed = abs(before) if (after == 0 or (before > 0) != (after > 0)) else abs(diff)
                    close_trade(s, d, px, closed)
                    open_trades[s]["fees"] += fee
                    open_trades[s]["pnl"] -= fee
                    if after == 0 or (before > 0) != (after > 0):
                        tr = open_trades.pop(s)
                        tr.update(exit_date=d, exit_price=px)
                        tr["return_pct"] = tr["pnl"] / tr["cost_basis"] * 100 if tr["cost_basis"] else None
                        trades.append(tr)
                if after != 0 and (before == 0 or (before > 0) != (after > 0)):
                    open_trades[s] = {"symbol": s, "side": "long" if after > 0 else "short", "entry_date": d, "entry_price": px,
                                      "qty": abs(after), "cost_basis": abs(after) * px, "pnl": -fee, "fees": fee, "closed_qty": 0}
                elif after != 0 and abs(after) > abs(before):
                    tr = open_trades[s]
                    add = abs(after) - abs(before)
                    tr["entry_price"] = (tr["entry_price"] * tr["qty"] + px * add) / (tr["qty"] + add)
                    tr["qty"] += add
                    tr["cost_basis"] += add * px
                    tr["pnl"] -= fee
                    tr["fees"] += fee
                shares[s] = after
            pending = None
        eq = cash + sum(shares[s] * closes[s][t] for s in syms)
        curve.append((d, eq))
        if any(shares[s] != 0 for s in syms):
            exposed_days += 1
        if targets[t] is not None and t + 1 < len(dates):
            pending = targets[t]
    # mark open trades at the last close (not closed: reported as open)
    for s, tr in open_trades.items():
        px = closes[s][-1]
        unreal = (px - tr["entry_price"]) * tr["qty"] * (1 if tr["side"] == "long" else -1)
        trades.append({**tr, "exit_date": None, "exit_price": None, "open": True, "unrealized": unreal,
                       "return_pct": (tr["pnl"] + unreal) / tr["cost_basis"] * 100 if tr["cost_basis"] else None})
    return {"curve": curve, "trades": trades, "exposure_pct": exposed_days / max(1, len(curve)) * 100, "final_shares": shares, "cash": cash}


def stats(curve: list[tuple[str, float]], rf_annual: float | None, trades: list[dict], exposure_pct: float) -> dict:
    vals = [v for _, v in curve]
    if len(vals) < 2 or vals[0] <= 0:
        raise BacktestError("not enough data for statistics")
    rets = [vals[i] / vals[i - 1] - 1 for i in range(1, len(vals)) if vals[i - 1] > 0]
    days = (date.fromisoformat(curve[-1][0]) - date.fromisoformat(curve[0][0])).days or 1
    total = vals[-1] / vals[0] - 1
    cagr = (vals[-1] / vals[0]) ** (365.25 / days) - 1 if vals[-1] > 0 else -1.0
    vol = statistics.pstdev(rets) * math.sqrt(252) if len(rets) > 1 else None
    sharpe = sortino = None
    if rf_annual is not None and len(rets) > 1:
        rf_d = (1 + rf_annual) ** (1 / 252) - 1
        ex = [r - rf_d for r in rets]
        sd = statistics.pstdev(ex)
        sharpe = statistics.fmean(ex) / sd * math.sqrt(252) if sd > 0 else None
        down = math.sqrt(sum(min(e, 0) ** 2 for e in ex) / len(ex))
        sortino = statistics.fmean(ex) / down * math.sqrt(252) if down > 0 else None
    # drawdown and its longest duration (peak to recovery, or to the end if not recovered)
    peak, peak_d = vals[0], curve[0][0]
    mdd, mdd_peak, mdd_trough = 0.0, curve[0][0], curve[0][0]
    longest, cur_start = 0, None
    for d, v in curve:
        if v >= peak:
            if cur_start is not None:
                longest = max(longest, (date.fromisoformat(d) - date.fromisoformat(cur_start)).days)
                cur_start = None
            peak, peak_d = v, d
        else:
            if cur_start is None:
                cur_start = peak_d
            dd = v / peak - 1
            if dd < mdd:
                mdd, mdd_peak, mdd_trough = dd, peak_d, d
    if cur_start is not None:
        longest = max(longest, (date.fromisoformat(curve[-1][0]) - date.fromisoformat(cur_start)).days)
    closed = [t for t in trades if not t.get("open")]
    wins = [t["pnl"] for t in closed if t["pnl"] > 0]
    losses = [t["pnl"] for t in closed if t["pnl"] <= 0]
    return {"start": curve[0][0], "end": curve[-1][0], "initial": vals[0], "final": vals[-1], "total_return_pct": total * 100,
            "cagr_pct": cagr * 100, "vol_pct": vol * 100 if vol is not None else None, "sharpe": sharpe, "sortino": sortino,
            "max_drawdown_pct": mdd * 100, "max_dd_peak": mdd_peak, "max_dd_trough": mdd_trough, "max_dd_duration_days": longest,
            "trades": len(closed), "open_trades": len(trades) - len(closed),
            "win_rate_pct": len(wins) / len(closed) * 100 if closed else None,
            "avg_win": statistics.fmean(wins) if wins else None, "avg_loss": statistics.fmean(losses) if losses else None,
            "exposure_pct": exposure_pct, "rf_annual_pct": rf_annual * 100 if rf_annual is not None else None}


# ================================================================== data
async def bars(symbol: str, adjusted: bool, years: float) -> tuple[list[dict], dict]:
    """Daily bars [{d, o, c}]. Split-adjusted ≤5y: existing history service (FMP, then Yahoo). Dividend-adjusted or longer: Yahoo."""
    if not adjusted and years <= 5:
        h = await get_history(symbol, "5Y")
        rows = [{"d": b.get("d"), "o": b.get("o"), "c": b.get("c")} for b in h.data["bars"] if b.get("o") and b.get("c") and b.get("d")]
        return rows, h.meta.to_dict()
    s = await fetch(f"bt:full:{symbol}", TTL["history_daily"], [("Yahoo (yfinance)", lambda: P.yahoo.daily_full(symbol))], f"full daily history {symbol}")
    rows = []
    for b in s.data["bars"]:
        if adjusted:
            if not b.get("ac"):
                continue
            f = b["ac"] / b["c"]
            rows.append({"d": b["d"], "o": b["o"] * f, "c": b["ac"]})
        else:
            rows.append({"d": b["d"], "o": b["o"], "c": b["c"]})
    return rows, s.meta.to_dict()


async def tbill_rate(start: str, end: str) -> tuple[float | None, str]:
    from .monitors import eco_series
    years = max(1, math.ceil((date.today() - date.fromisoformat(start)).days / 365.25) + 1)
    try:
        s = await eco_series("DTB3", min(years, 70))
    except DataUnavailable as e:
        return None, f"3-month T-bill rate unavailable ({e.reason}) — Sharpe/Sortino N/A"
    obs = [o["value"] for o in s["observations"] if start <= o["date"] <= end]
    if not obs:
        return None, "no T-bill observations in the backtest window — Sharpe/Sortino N/A"
    return statistics.fmean(obs) / 100, f"average 3-month T-bill rate over the period (FRED DTB3, {len(obs)} observations)"


def _clean(body: dict) -> dict:
    st = body.get("strategy")
    if st not in STRATEGIES:
        raise BacktestError(f"strategy must be one of {', '.join(STRATEGIES)}")
    tickers = [str(t).upper().strip() for t in (body.get("tickers") or []) if str(t).strip()]
    tickers = list(dict.fromkeys(tickers))
    if not tickers:
        raise BacktestError("enter at least one ticker")
    if st not in MULTI and len(tickers) != 1:
        raise BacktestError(f"{STRATEGIES[st]} runs on one ticker")
    if st in MULTI and len(tickers) > 20:
        raise BacktestError("at most 20 tickers")
    years = float(body.get("years") or 5)
    if not 0.5 <= years <= 50:
        raise BacktestError("period must be between 0.5 and 50 years")
    capital = float(body.get("capital") or 100_000)
    cb, sb = float(body.get("commission_bps") or 0), float(body.get("slippage_bps") or 0)
    if capital <= 0 or not 0 <= cb <= 500 or not 0 <= sb <= 500:
        raise BacktestError("capital must be > 0 and costs between 0 and 500 bps")
    sizing = body.get("sizing") or {"kind": "all_in"}
    if sizing.get("kind") not in ("all_in", "fixed", "pct"):
        raise BacktestError("sizing must be all_in, fixed or pct")
    if sizing["kind"] == "pct" and not 0 < float(sizing.get("value") or 0) <= 100:
        raise BacktestError("% of equity must be between 0 and 100")
    if sizing["kind"] == "fixed" and float(sizing.get("value") or 0) <= 0:
        raise BacktestError("fixed $ amount must be > 0")
    return {"strategy": st, "tickers": tickers, "years": years, "capital": capital, "commission_bps": cb, "slippage_bps": sb,
            "sizing": sizing, "long_short": bool(body.get("long_short")), "adjusted": bool(body.get("adjusted")), "params": body.get("params") or {}}


async def run(body: dict) -> dict:
    cfg = _clean(body)
    syms = cfg["tickers"]
    warm = 300 if cfg["strategy"] in ("momentum",) else 260
    res = await asyncio.gather(*(bars(s, cfg["adjusted"], cfg["years"] + warm / 252) for s in syms), return_exceptions=True)
    data, metas = {}, {}
    for s, r in zip(syms, res):
        if isinstance(r, Exception):
            reason = r.reason if isinstance(r, DataUnavailable) else str(r)
            raise DataUnavailable(f"price history for {s}", [NotFound("history", reason).as_attempt()])
        data[s], metas[s] = r
    common = sorted(set.intersection(*(set(b["d"] for b in data[s]) for s in syms)))
    if len(common) < 30:
        raise BacktestError("fewer than 30 common trading days across the tickers")
    idx = {s: {b["d"]: b for b in data[s]} for s in syms}
    opens = {s: [idx[s][d]["o"] for d in common] for s in syms}
    closes = {s: [idx[s][d]["c"] for d in common] for s in syms}
    start_cut = date.today().toordinal() - int(cfg["years"] * 365.25)
    start_index = next((i for i, d in enumerate(common) if date.fromisoformat(d).toordinal() >= start_cut), 0)
    notes = []
    if start_index == 0 and date.fromisoformat(common[0]).toordinal() > start_cut:
        notes.append(f"History only goes back to {common[0]} for all tickers together — the backtest starts there.")
    if cfg["strategy"] in MULTI:
        targets = multi_signals(cfg["strategy"], common, closes, cfg["params"], cfg["long_short"])
    else:
        s0 = syms[0]
        sig = single_signals(cfg["strategy"], closes[s0], cfg["params"], cfg["long_short"])
        targets = [None if v is None else {s0: float(v)} for v in sig]
    # signals before the start only set the state that is in force at the start
    if start_index > 0:
        state = next((targets[t] for t in range(start_index - 1, -1, -1) if targets[t] is not None), None)
        targets = [None] * start_index + targets[start_index:]
        if state is not None and targets[start_index] is None:
            targets[start_index] = state
            if cfg["strategy"] not in ("buy_hold", "rebalance"):
                notes.append("Indicators were warmed up on data before the start date; their state on the start date sets the opening position.")
    if cfg["strategy"] == "buy_hold":
        targets = [None] * len(common)
        targets[start_index] = {syms[0]: 1.0}
    sim = simulate(common, opens, closes, targets, cfg["capital"], cfg["commission_bps"], cfg["slippage_bps"], cfg["sizing"], start_index)
    rf, rf_note = await tbill_rate(sim["curve"][0][0], sim["curve"][-1][0])
    st = stats(sim["curve"], rf, sim["trades"], sim["exposure_pct"])
    # benchmark: SPY buy-and-hold, same price basis, from the first execution open, no costs
    bench, bench_na = None, None
    try:
        sb, _ = await bars("SPY", cfg["adjusted"], cfg["years"] + warm / 252)
        bmap = {b["d"]: b for b in sb}
        first_trade_day = common[min(start_index + 1, len(common) - 1)]
        if first_trade_day in bmap:
            o0 = bmap[first_trade_day]["o"]
            bench = [(d, cfg["capital"] * bmap[d]["c"] / o0 if d >= first_trade_day else cfg["capital"]) for d, _ in sim["curve"] if d in bmap]
            bst = stats(bench, rf, [], 100.0)
        else:
            bench_na = "SPY has no bar on the first trading day"
    except (DataUnavailable, BacktestError) as e:
        bench_na = getattr(e, "reason", str(e))
    warnings = list(WARNINGS)
    warnings.append("Prices include dividends (total-return adjusted)." if cfg["adjusted"] else
                    "Dividends are EXCLUDED (split-adjusted prices only) — choose 'adjusted prices' to include them.")
    if cfg["long_short"]:
        warnings.append("Short positions: no borrow fees or availability limits are modelled.")
    return {"simulated": True, "config": cfg, "name": STRATEGIES[cfg["strategy"]], "stats": st,
            "curve": [[d, v] for d, v in sim["curve"]], "benchmark": [[d, v] for d, v in bench] if bench else None,
            "benchmark_stats": bst if bench else None, "benchmark_na": bench_na, "benchmark_label": "SPY buy-and-hold (no costs)",
            "trades": sim["trades"][-500:], "trades_total": len(sim["trades"]), "rf_note": rf_note, "notes": notes,
            "warnings": warnings, "sources": metas}
