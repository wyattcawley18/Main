"""Yahoo Finance via yfinance — FALLBACK / GAP-FILL ONLY.

Used where the primary free tiers have no coverage (indices, futures, FX intraday, bid/ask, volume,
intraday & >5y history, options) or when a primary provider is rate limited. Unofficial API, so it is
rate limited conservatively and every value is labelled with its source.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timezone

from ..core.markets import classify, eod_meta, market_meta
from ..core.models import Meta, NotFound, ProviderDown, RateLimited, Sourced, iso, utcnow
from ..core.ratelimit import TokenBucket

NAME = "Yahoo (yfinance)"
log = logging.getLogger("atlas.yahoo")
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
SPARK_URL = "https://query1.finance.yahoo.com/v7/finance/spark"

# span -> (period, interval)
SPANS = {
    "1D": ("1d", "1m"),
    "5D": ("5d", "5m"),
    "1M": ("1mo", "30m"),
    "6M": ("6mo", "1d"),
    "YTD": ("ytd", "1d"),
    "1Y": ("1y", "1d"),
    "2Y": ("2y", "1d"),
    "5Y": ("5y", "1d"),
    "10Y": ("10y", "1d"),
    "MAX": ("max", "1mo"),
}


def clean(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        f = float(x)
        return None if math.isnan(f) or math.isinf(f) else x
    try:
        f = float(x)
    except (TypeError, ValueError):
        return x
    return None if math.isnan(f) or math.isinf(f) else f


def _ts(x) -> datetime | None:
    if isinstance(x, (int, float)) and x > 0:
        return datetime.fromtimestamp(x, tz=timezone.utc)
    if hasattr(x, "to_pydatetime"):
        return x.to_pydatetime().astimezone(timezone.utc)
    return None


def quote_meta(symbol: str, raw: dict) -> Meta:
    as_of = _ts(raw.get("regularMarketTime"))
    src = raw.get("quoteSourceName") or ""
    declared = raw.get("exchangeDataDelayedBy") if "real time" not in src.lower() else None
    always_open = raw.get("quoteType") in ("CRYPTOCURRENCY",)
    fr, dm = classify(as_of, symbol=symbol, declared_delay_min=declared or None, always_open=always_open)
    if raw.get("quoteType") in ("CURRENCY", "FUTURE") and as_of is not None:
        # FX/futures trade ~24h on weekdays: judge by age, not by the NYSE session.
        fr, dm = classify(as_of, symbol=symbol, always_open=as_of.weekday() < 5 and (utcnow() - as_of).days < 1)
    m = Meta(source=NAME, fetched_at=iso(utcnow()), as_of=iso(as_of), freshness=fr, delay_min=dm)
    if src:
        m = m.with_(note=f"Quote source: {src}")
    return m


def normalize_quote(symbol: str, q: dict) -> dict:
    last = clean(q.get("regularMarketPrice"))
    prev = clean(q.get("regularMarketPreviousClose"))
    return {
        "symbol": symbol,
        "name": q.get("longName") or q.get("shortName"),
        "last": last,
        "change": clean(q.get("regularMarketChange")),
        "change_pct": clean(q.get("regularMarketChangePercent")),
        "open": clean(q.get("regularMarketOpen")),
        "high": clean(q.get("regularMarketDayHigh")),
        "low": clean(q.get("regularMarketDayLow")),
        "prev_close": prev,
        "volume": clean(q.get("regularMarketVolume")),
        "avg_volume_3m": clean(q.get("averageDailyVolume3Month")),
        "avg_volume_10d": clean(q.get("averageDailyVolume10Day")),
        "bid": clean(q.get("bid")) or None,
        "ask": clean(q.get("ask")) or None,
        "bid_size": clean(q.get("bidSize")) or None,
        "ask_size": clean(q.get("askSize")) or None,
        "high_52w": clean(q.get("fiftyTwoWeekHigh")),
        "low_52w": clean(q.get("fiftyTwoWeekLow")),
        "market_cap": clean(q.get("marketCap")),
        "currency": q.get("currency"),
        "exchange": q.get("fullExchangeName") or q.get("exchange"),
        "quote_type": q.get("quoteType"),
        "market_state": q.get("marketState"),
        "pre_price": clean(q.get("preMarketPrice")),
        "pre_time": iso(_ts(q.get("preMarketTime"))),
        "post_price": clean(q.get("postMarketPrice")),
        "post_time": iso(_ts(q.get("postMarketTime"))),
    }


class Yahoo:
    name = NAME

    def __init__(self):
        self.bucket = TokenBucket(NAME, rate=60, per=60, capacity=15)
        self._data = None
        self._logged: set[str] = set()

    def _yf(self):
        if self._data is None:
            from yfinance.data import YfData
            self._data = YfData()
        return self._data

    async def _run(self, fn, *a, max_wait: float = 4, **kw):
        await self.bucket.acquire(max_wait=max_wait)
        try:
            return await asyncio.to_thread(fn, *a, **kw)
        except (NotFound, RateLimited):
            raise
        except Exception as e:
            msg = str(e)
            if "Too Many Requests" in msg or "Rate limit" in msg or "429" in msg:
                self.bucket.penalize(60)
                raise RateLimited(NAME, "Yahoo rate limited the request")
            if type(e).__name__ not in self._logged:              # full traceback once per error type, in the server log
                self._logged.add(type(e).__name__)
                log.warning("Yahoo call %s failed", getattr(fn, "__name__", "?"), exc_info=True)
            raise ProviderDown(NAME, f"{type(e).__name__}: {msg[:120]}")

    def _get_json_sync(self, url: str, params: dict) -> dict:
        r = self._yf().get(url, params=params)
        if r.status_code == 429:
            raise RateLimited(NAME, "Yahoo returned 429")
        if r.status_code >= 400:
            raise ProviderDown(NAME, f"HTTP {r.status_code}")
        return r.json()

    # ------------------------------------------------------------------ batch quotes
    async def quotes(self, symbols: list[str]) -> dict[str, Sourced]:
        """Up to ~150 symbols per call. Unknown symbols are simply absent from the result."""
        out: dict[str, Sourced] = {}
        for i in range(0, len(symbols), 150):
            chunk = symbols[i:i + 150]
            j = await self._run(self._get_json_sync, QUOTE_URL, {"symbols": ",".join(chunk)})
            for q in (j.get("quoteResponse") or {}).get("result") or []:
                sym = q.get("symbol")
                if not sym or q.get("regularMarketPrice") is None:
                    continue
                out[sym.upper()] = Sourced(normalize_quote(sym.upper(), q), quote_meta(sym, q))
        return out

    async def quote(self, symbol: str) -> Sourced:
        res = await self.quotes([symbol])
        if symbol.upper() not in res:
            raise NotFound(NAME, f"no quote for {symbol}")
        return res[symbol.upper()]

    async def spark(self, symbols: list[str], range_: str = "1d", interval: str = "5m") -> dict[str, dict]:
        """Batch mini-series (used by tape/monitors). Returns sym -> {meta, t[], c[]}."""
        j = await self._run(self._get_json_sync, SPARK_URL,
                            {"symbols": ",".join(symbols), "range": range_, "interval": interval})
        out = {}
        for res in (j.get("spark") or {}).get("result") or []:
            resp = (res.get("response") or [{}])[0]
            closes = (((resp.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
            out[res["symbol"].upper()] = {"meta": resp.get("meta") or {}, "t": resp.get("timestamp") or [], "c": closes}
        return out

    # ------------------------------------------------------------------ history
    @staticmethod
    def _history_sync(symbol: str, period: str, interval: str):
        import yfinance as yf
        t = yf.Ticker(symbol)
        df = t.history(period=period, interval=interval, auto_adjust=False, actions=False)
        try:
            md = dict(t.history_metadata or {})
        except Exception:
            md = {}
        return df, md

    async def history(self, symbol: str, span: str) -> Sourced:
        period, interval = SPANS.get(span, SPANS["1Y"])
        df, md = await self._run(self._history_sync, symbol, period, interval)
        if df is None or df.empty:
            raise NotFound(NAME, f"no price history for {symbol}")
        bars = []
        intraday = interval[-1] in "mh"
        for ts, row in df.iterrows():
            c = clean(row.get("Close"))
            if c is None:
                continue
            bar = {"t": int(ts.timestamp()), "o": clean(row.get("Open")), "h": clean(row.get("High")),
                   "l": clean(row.get("Low")), "c": c, "v": clean(row.get("Volume"))}
            if not intraday:
                bar["d"] = ts.date().isoformat()  # trading date in the exchange's own timezone (DST-safe)
            bars.append(bar)
        if not bars:
            raise NotFound(NAME, f"no price history for {symbol}")
        last = datetime.fromtimestamp(bars[-1]["t"], tz=timezone.utc)
        if intraday:
            meta = market_meta(NAME, _ts(md.get("regularMarketTime")) or last, symbol)
        else:
            meta = eod_meta(NAME, as_of=last)
        data = {"interval": interval, "bars": bars, "gmtoffset": md.get("gmtoffset"),
                "exchange_tz": md.get("exchangeTimezoneName"), "currency": md.get("currency")}
        return Sourced(data, meta)

    @staticmethod
    def _daily_full_sync(symbol: str):
        import yfinance as yf
        return yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=False, actions=False)

    async def daily_full(self, symbol: str) -> Sourced:
        """All daily bars with Yahoo's split-adjusted OHLC plus Adj Close (also dividend-adjusted), for backtests."""
        df = await self._run(self._daily_full_sync, symbol, max_wait=8)
        if df is None or df.empty:
            raise NotFound(NAME, f"no price history for {symbol}")
        bars = []
        for ts, row in df.iterrows():
            o, c, ac = clean(row.get("Open")), clean(row.get("Close")), clean(row.get("Adj Close"))
            if c is None or o is None:
                continue
            bars.append({"d": ts.date().isoformat(), "o": o, "c": c, "ac": ac})
        if not bars:
            raise NotFound(NAME, f"no price history for {symbol}")
        return Sourced({"bars": bars}, eod_meta(NAME, as_of=bars[-1]["d"], note="Yahoo daily history (split-adjusted; Adj Close also dividend-adjusted)"))

    async def intraday_vwap(self, symbol: str) -> Sourced:
        """Session VWAP computed locally from today's 1-minute bars: sum(typical*vol)/sum(vol)."""
        h = await self.history(symbol, "1D")
        bars = [b for b in h.data["bars"] if b.get("v")]
        vol = sum(b["v"] for b in bars)
        if not bars or vol <= 0:
            raise NotFound(NAME, "no intraday volume to compute VWAP")
        pv = sum(((b["h"] + b["l"] + b["c"]) / 3) * b["v"] for b in bars if b["h"] is not None and b["l"] is not None)
        return Sourced({"vwap": pv / vol, "bars": len(bars)},
                       h.meta.with_(note="VWAP computed locally from 1-min bars"))

    # ------------------------------------------------------------------ quote summary (profile gap-fill)
    @staticmethod
    def _info_sync(symbol: str) -> dict:
        import yfinance as yf
        return dict(yf.Ticker(symbol).info or {})

    async def info(self, symbol: str) -> Sourced:
        info = await self._run(self._info_sync, symbol)
        if not info or (info.get("quoteType") is None and info.get("regularMarketPrice") is None):
            raise NotFound(NAME, f"no quote summary for {symbol}")
        if info.get("dividendYield") is not None:
            info["dividendYieldPct"] = info["dividendYield"]  # yfinance reports this in percent
        if info.get("city") or info.get("country"):
            info["hq"] = ", ".join(x for x in (info.get("address1"), info.get("city"), info.get("state"), info.get("country")) if x)
        now = utcnow().timestamp()
        future = [t for t in (info.get("earningsTimestamp"), info.get("earningsTimestampStart")) if isinstance(t, (int, float)) and t > now]
        if future:
            info["nextEarnings"] = datetime.fromtimestamp(min(future), tz=timezone.utc).date().isoformat()
        return Sourced(info, eod_meta(NAME, note="Yahoo quote summary (gap-fill)"))

    # ------------------------------------------------------------------ holders / dividends (gap-fill)
    @staticmethod
    def _holders_sync(symbol: str):
        import yfinance as yf
        t = yf.Ticker(symbol)
        inst = t.institutional_holders
        funds = t.mutualfund_holders
        major = t.major_holders

        def recs(df):
            if df is None or getattr(df, "empty", True):
                return []
            out = []
            for r in df.to_dict("records"):
                out.append({k: (v.isoformat()[:10] if hasattr(v, "isoformat") else clean(v)) for k, v in r.items()})
            return out
        maj = {}
        if major is not None and not getattr(major, "empty", True):
            try:
                maj = {k: clean(v) for k, v in major["Value"].to_dict().items()}
            except Exception:
                maj = {}
        return recs(inst), recs(funds), maj

    async def holders(self, symbol: str) -> Sourced:
        inst, funds, major = await self._run(self._holders_sync, symbol)
        if not inst and not funds:
            raise NotFound(NAME, f"no institutional holder data for {symbol}")
        as_of = max((r.get("Date Reported") for r in inst + funds if r.get("Date Reported")), default=None)
        return Sourced({"institutions": inst, "funds": funds, "summary": major},
                       eod_meta(NAME, as_of=as_of, note="Aggregated from 13F filings by Yahoo (gap-fill: not on free FMP/Finnhub plans)"))

    @staticmethod
    def _dividends_sync(symbol: str):
        import yfinance as yf
        s = yf.Ticker(symbol).dividends
        if s is None or s.empty:
            return []
        return [{"date": ts.date().isoformat(), "amount": float(v)} for ts, v in s.items()]

    async def dividends(self, symbol: str) -> Sourced:
        rows = await self._run(self._dividends_sync, symbol)
        if not rows:
            raise NotFound(NAME, f"no dividend history for {symbol}")
        return Sourced(rows, eod_meta(NAME, as_of=rows[-1]["date"], note="Ex-dividend dates & amounts (split-adjusted); gap-fill: FMP free returns 5 records"))

    # ------------------------------------------------------------------ predefined screeners (movers)
    @staticmethod
    def _screen_sync(name: str, count: int):
        import yfinance as yf
        return yf.screen(name, count=count)

    async def screen(self, kind: str, count: int = 50) -> Sourced:
        name = {"gainers": "day_gainers", "losers": "day_losers", "active": "most_actives"}[kind]
        j = await self._run(self._screen_sync, name, count)
        quotes = (j or {}).get("quotes") or []
        if not quotes:
            raise NotFound(NAME, f"no {kind} returned")
        rows = []
        latest = None
        for q in quotes:
            t = _ts(q.get("regularMarketTime"))
            latest = max(latest, t) if latest and t else (t or latest)
            rows.append({"symbol": q.get("symbol"), "name": q.get("shortName") or q.get("longName"),
                         "last": clean(q.get("regularMarketPrice")), "change": clean(q.get("regularMarketChange")),
                         "change_pct": clean(q.get("regularMarketChangePercent")), "volume": clean(q.get("regularMarketVolume")),
                         "avg_volume_3m": clean(q.get("averageDailyVolume3Month")), "market_cap": clean(q.get("marketCap")),
                         "exchange": q.get("fullExchangeName")})
        meta = market_meta(NAME, latest, "")
        return Sourced(rows, meta.with_(note=f"Yahoo predefined screen '{name}' (US, liquid large/mid caps)"))

    # ------------------------------------------------------------------ equity screener (server-side query)
    @staticmethod
    def _equity_screen_sync(criteria: dict, size: int, sort_field: str, sort_asc: bool):
        import yfinance as yf
        from yfinance import EquityQuery as EQ
        parts = [EQ("eq", ["region", "us"])]

        def rng(field, lo, hi):
            if lo is not None and hi is not None:
                parts.append(EQ("btwn", [field, lo, hi]))
            elif lo is not None:
                parts.append(EQ("gte", [field, lo]))
            elif hi is not None:
                parts.append(EQ("lte", [field, hi]))

        c = criteria
        rng("intradaymarketcap", c.get("market_cap_min"), c.get("market_cap_max"))
        rng("intradayprice", c.get("price_min"), c.get("price_max"))
        rng("peratio.lasttwelvemonths", c.get("pe_min"), c.get("pe_max"))
        rng("pricebookratio.quarterly", c.get("pb_min"), c.get("pb_max"))
        rng("forward_dividend_yield", c.get("div_yield_min"), c.get("div_yield_max"))
        rng("totalrevenues1yrgrowth.lasttwelvemonths", c.get("rev_growth_min"), c.get("rev_growth_max"))
        rng("netincomemargin.lasttwelvemonths", c.get("net_margin_min"), None)
        rng("returnonequity.lasttwelvemonths", c.get("roe_min"), None)
        rng("beta", c.get("beta_min"), c.get("beta_max"))
        rng("avgdailyvol3m", c.get("avg_vol_min"), None)
        rng("intradaypricechange", c.get("chg_pct_min"), c.get("chg_pct_max"))
        if c.get("sector"):
            parts.append(EQ("eq", ["sector", c["sector"]]))
        if c.get("exchange"):
            parts.append(EQ("is-in", ["exchange", *c["exchange"]]) if isinstance(c["exchange"], list) else EQ("eq", ["exchange", c["exchange"]]))
        q = EQ("and", parts) if len(parts) > 1 else parts[0]
        return yf.screen(q, sortField=sort_field, sortAsc=sort_asc, size=size)

    async def equity_screen(self, criteria: dict, size: int = 100, sort_field: str = "intradaymarketcap", sort_asc: bool = False) -> Sourced:
        j = await self._run(self._equity_screen_sync, criteria, size, sort_field, sort_asc)
        quotes = (j or {}).get("quotes") or []
        rows = []
        for q in quotes:
            rows.append({"symbol": q.get("symbol"), "name": q.get("longName") or q.get("shortName"),
                         "last": clean(q.get("regularMarketPrice")), "change_pct": clean(q.get("regularMarketChangePercent")),
                         "market_cap": clean(q.get("marketCap")), "pe": clean(q.get("trailingPE")), "fwd_pe": clean(q.get("forwardPE")),
                         "pb": clean(q.get("priceToBook")), "div_yield": clean(q.get("dividendYield")),
                         "volume": clean(q.get("regularMarketVolume")), "avg_volume_3m": clean(q.get("averageDailyVolume3Month")),
                         "ret_52w": clean(q.get("fiftyTwoWeekChangePercent")), "eps_ttm": clean(q.get("epsTrailingTwelveMonths")),
                         "exchange": q.get("fullExchangeName"), "as_of": _ts(q.get("regularMarketTime"))})
        latest = max((r["as_of"] for r in rows if r["as_of"]), default=None)
        for r in rows:
            r["as_of"] = iso(r["as_of"])
        meta = market_meta(NAME, latest, "").with_(note=f"Yahoo equity screen · {(j or {}).get('total', len(rows))} total matches")
        return Sourced({"rows": rows, "total": (j or {}).get("total")}, meta)

    # ------------------------------------------------------------------ options
    @staticmethod
    def _expirations_sync(symbol: str):
        import yfinance as yf
        return list(yf.Ticker(symbol).options or [])

    async def option_expirations(self, symbol: str) -> Sourced:
        exps = await self._run(self._expirations_sync, symbol)
        if not exps:
            raise NotFound(NAME, f"no listed options for {symbol}")
        return Sourced(exps, Meta(source=NAME, fetched_at=iso(utcnow()), freshness="DELAYED", note="Listed expirations"))

    @staticmethod
    def _chain_sync(symbol: str, exp: str):
        import yfinance as yf
        ch = yf.Ticker(symbol).option_chain(exp)

        def recs(df):
            out = []
            for r in df.to_dict("records"):
                lt = r.get("lastTradeDate")
                out.append({"contract": r.get("contractSymbol"), "strike": clean(r.get("strike")), "last": clean(r.get("lastPrice")),
                            "bid": clean(r.get("bid")), "ask": clean(r.get("ask")), "change": clean(r.get("change")),
                            "volume": clean(r.get("volume")), "oi": clean(r.get("openInterest")), "iv": clean(r.get("impliedVolatility")),
                            "itm": bool(r.get("inTheMoney")), "last_trade": lt.isoformat() if hasattr(lt, "isoformat") else None})
            return out
        return recs(ch.calls), recs(ch.puts)

    async def option_chain(self, symbol: str, exp: str) -> Sourced:
        calls, puts = await self._run(self._chain_sync, symbol, exp)
        if not calls and not puts:
            raise NotFound(NAME, f"empty option chain for {symbol} {exp}")
        latest = max((r["last_trade"] for r in calls + puts if r["last_trade"]), default=None)
        as_of = datetime.fromisoformat(latest) if latest else None
        meta = market_meta(NAME, as_of, symbol, declared_delay_min=15).with_(note="Option quotes delayed ≥15 min (OPRA via Yahoo)")
        return Sourced({"calls": calls, "puts": puts}, meta)


    # ------------------------------------------------------------------ earnings dates (EARN)
    @staticmethod
    def _earnings_dates_sync(symbol: str, limit: int):
        import yfinance as yf
        df = yf.Ticker(symbol).get_earnings_dates(limit=limit)
        if df is None or df.empty:
            return []
        out = []
        for ts, r in df.iterrows():
            out.append({"when": ts.isoformat(), "eps_est": clean(r.get("EPS Estimate")), "eps_actual": clean(r.get("Reported EPS")),
                        "surprise_pct": clean(r.get("Surprise(%)"))})
        return out

    async def earnings_dates(self, symbol: str, limit: int = 16) -> Sourced:
        """Past and next report dates WITH the announcement time (US/Eastern), EPS estimate/actual, surprise %."""
        rows = await self._run(self._earnings_dates_sync, symbol, limit)
        if not rows:
            raise NotFound(NAME, f"no earnings dates for {symbol} (funds, indices and unknown tickers have none)")
        past = [r for r in rows if r["eps_actual"] is not None]
        return Sourced(rows, eod_meta(NAME, as_of=past[0]["when"][:10] if past else None, note="Yahoo earnings calendar"))

    # ------------------------------------------------------------------ splits (paper-trading corporate actions)
    @staticmethod
    def _splits_sync(symbol: str):
        import yfinance as yf
        s = yf.Ticker(symbol).splits
        if s is None or s.empty:
            return []
        return [{"date": ts.date().isoformat(), "ratio": float(v)} for ts, v in s.items() if v and v > 0]

    async def splits(self, symbol: str) -> Sourced:
        rows = await self._run(self._splits_sync, symbol)
        return Sourced(rows, eod_meta(NAME, as_of=rows[-1]["date"] if rows else None, note="Split history (ratio = new shares per old share)"))
