# Atlas Terminal

A keyboard-driven, multi-panel market workstation that runs locally on your machine.
Black screen, amber text, dense tables, a command line in every panel — and every number
tells you where it came from and how fresh it is.

> The name lives in one place: `atlas.config.json` → `app_name`. Change it and restart.

---

## 1. Requirements

| Tool | Version | Windows install |
|---|---|---|
| Python | 3.11 or newer | https://www.python.org/downloads/ — tick **"Add python.exe to PATH"** |
| Node.js | 20 or newer (LTS) | https://nodejs.org/ |

Check: `py --version` (or `python --version`) and `node --version`.

## 2. Start it (one command)

**Windows:** double-click `start.bat`, or in a terminal:

```bat
start.bat
```

**macOS / Linux:**

```bash
./start.sh
```

The first run creates `.venv`, installs packages, builds the UI (about a minute), then opens
http://localhost:8765. Later runs start in seconds. Options: `--no-browser`, `--port 9000`,
`--rebuild`, `--dev` (Vite hot reload on :5173).

## 3. API keys

Copy `.env.example` to `.env` (the start script does this for you) and paste your keys.
`.env` is git-ignored; keys are never hard-coded. Every key is optional — a function whose
provider has no key shows `N/A` with the reason instead of failing.

| Provider | Used for | Free tier (checked Dec 2026) | Sign up | `.env` |
|---|---|---|---|---|
| Finnhub | Quotes, live trade stream, news, earnings calendar, insiders, recommendations | 60 calls/min, WebSocket ≤ 50 symbols | https://finnhub.io/register | `FINNHUB_API_KEY` |
| Financial Modeling Prep | Profiles, statements, ratios, estimates, peers, screener, EOD history | 250 calls/day, US only, 5y history | https://site.financialmodelingprep.com/register | `FMP_API_KEY` |
| FRED | Economic series | 120 calls/min | https://fredaccount.stlouisfed.org/apikeys | `FRED_API_KEY` |
| CoinGecko (optional) | Crypto | Demo key: 100/min, 10k/month (≈5/min keyless) | https://www.coingecko.com/en/developers/dashboard | `COINGECKO_API_KEY` |
| SEC EDGAR | Filings, 13F, XBRL, ticker list | 10 req/s, **requires** a contact User-Agent | — | `SEC_USER_AGENT="Your Name you@email.com"` |
| US Treasury, Frankfurter (ECB), Yahoo (yfinance) | Yield curve, FX, gap-fill | No key | — | — |

## 4. Using it

* `TICKER FUNCTION` ⏎ — e.g. `AAPL DES`, `MSFT CH 5Y`
* `FUNCTION` ⏎ — runs on the panel's current ticker (or market-wide, e.g. `WM`)
* `TICKER` ⏎ — change ticker, keep the function
* Autocomplete by symbol **or company name**; `Tab` accepts; `↑/↓` history; `Esc` back
* `/` focus command line · `Ctrl+1…6` (or `Alt+1…6`) focus panel · `Ctrl+K` palette · `F1` help
* Click a panel's colored square to put it in a **link group**: panels with the same color share a ticker
* Layout buttons `1 2 4 6` (top right); drag the dividers to resize; save/load layouts from `Ctrl+K`
* Hover any number → source, data timestamp, `REAL-TIME` / `DELAYED n m` / `END-OF-DAY`
* Every table: click headers to sort, `−/+` decimals, `CSV` export

### Functions

| Code | What it does | Example |
|---|---|---|
| DES | Company overview: description, sector, industry, employees, HQ, market cap, EV, P/E, P/B, EV/EBITDA, yield, beta, 52w range, shares out, float, next earnings | `AAPL DES` |
| Q | Detailed quote: last, change, bid/ask, volume vs average, day range, session VWAP | `MSFT Q` |
| CH | Chart 1D–MAX, candles/line/area, volume, SMA/EMA/Bollinger/RSI/MACD, compare ≤5 tickers (% normalised), crosshair readout, trendlines | `AAPL CH 1Y`, `SPY CH 5Y QQQ IWM` |
| WL | Unlimited live watchlists with selectable columns | `WL` |
| FIN | Income statement, balance sheet, cash flow, key ratios; annual/quarterly; 5 or 10 years; YoY %; source AUTO/FMP/SEC | `AAPL FIN`, `MSFT FIN RATIOS` |
| EST | Price-target consensus & upside, recommendation breakdown and trend, annual EPS/revenue estimates, earnings surprises | `NVDA EST` |
| CMP | Peer table (valuation, growth, margins, returns); add/remove peers, saved per ticker | `MSFT CMP` |
| NEWS | Ticker news, newest first, with source and timestamp; toggle to top market headlines | `AAPL NEWS`, `NEWS` |
| FIL | SEC filings with form filters and text search; opens the document inside the panel | `TSLA FIL`, `AAPL FIL 10-K` |
| OWN | Top institutional and fund holders (13F), insider transactions, net buy/sell over 3/6/12 months | `AAPL OWN` |
| DIV | Dividend history, annual totals, 1/3/5/10-year growth, payout ratio, yield, frequency | `KO DIV` |
| WM | World equity indices by region (Americas / Europe / Asia-Pacific), live, with local session status and last update | `WM` |
| MOV | Top gainers, losers, most active — large/mid caps (Yahoo screens) or all US listings (FMP) with a min-price filter | `MOV` |
| HEAT | S&P 500 treemap by GICS sector, sized by market cap, colored by % change; zoom into a sector | `HEAT` |
| FX | Live majors strip plus a 16-currency cross-rate matrix (ECB reference rates) with 1-day % change | `FX` |
| CRV | US Treasury par curve with 1W/1M/1Y-ago overlays, tenor changes in bp, 2s10s spread history | `CRV` |
| CMDTY | Energy, metals, agriculture: front-month futures and ETF proxies, each labelled | `CMDTY` |
| CRYPTO | Top 100 coins by market cap with 1h/24h/7d change | `CRYPTO` |
| ECO | FRED release calendar (needs FRED key) and a FRED series browser with charts, search, YoY | `ECO`, `ECO UNRATE` |
| CAL | Earnings calendar this/next week with estimates/actuals; filter by day, listing, text | `CAL` |
| *(more functions are added phase by phase — see HELP / F1)* | | |

## 5. Data honesty rules

* Every value carries `{source, fetched_at, as_of, freshness}` and shows it on hover.
* Freshness is computed from the data's **own timestamp** and the exchange calendar:
  `REAL-TIME` (≤ 90 s old while the market is open), `DELAYED n m`, or `END-OF-DAY`.
* Nothing is estimated or filled in. Missing values render as `N/A` with the reason
  (no key, not on your plan, rate limited, not reported, symbol not found).
* If every provider fails but an older cached copy exists, it is shown marked **STALE**
  with the failure reason.

## 6. Architecture

```
backend/app/
  core/        cache (memory + SQLite, single-flight, stale-on-error), rate limits (token bucket + persistent daily quota),
               market calendar & freshness, SQLite, HTTP error translation, provider health
  providers/   one module per source (finnhub, fmp, sec, yahoo, ...) behind per-data-type interfaces (base.py)
  services/    per-function logic choosing provider chains (swap sources here without touching the UI)
  routers/     REST API      /ws  live quote hub (Finnhub WebSocket + budgeted polling)
frontend/src/
  core/        store (panels, links, history), command parser, fuzzy search, live socket, indicators
  components/  workspace, panel, command line, data table (virtualised), tooltips
  functions/   one module per function code
```

Cache TTLs: quotes 5 s · intraday history 60 s · daily history 12 h · fundamentals 24 h · filings 6 h ·
news 5 min · FX/curve 1 h · crypto 60 s. Entries ≥ 10 min persist in SQLite (`data/atlas.sqlite3`), so
restarts don't burn the FMP daily quota.

## 7. Tests

```bash
.venv/bin/python -m pytest backend/tests        # Windows: .venv\Scripts\python -m pytest backend\tests
cd frontend && npm test
```

## 8. Known data limitations

* **Finnhub free** has no index, futures or FX quotes and no candles; those come from Yahoo (yfinance) and are labelled as such.
* **FMP free** allows 250 calls/day, ~5 years of prices and limited statement history; the app counts calls and stops at 240.
* **Yahoo (yfinance)** is unofficial and may throttle; it is used only to fill gaps the free tiers don't cover and as a fallback.
* **FMP free** returns at most 5 rows per list (statements, earnings, dividends). FIN switches to **SEC XBRL** (as filed, 10+ years) beyond 5 periods. SEC quarterly figures that are only filed year-to-date are derived by subtracting consecutive YTD values and are labelled "derived".
* **Institutional holders (13F)** and full **dividend history** are not on the free FMP/Finnhub plans; they come from Yahoo (top 10 holders as published by Yahoo).
* **Price targets / estimates** for some small caps are not covered by the FMP free plan — shown as N/A with FMP's reason.
* **Peer metrics** cost one Finnhub call per peer (60/min); CMP fills in progressively on first load, then is cached for 6 h.
* **S&P 500 members** come from State Street's daily SPY holdings file; **sectors** from the 11 Select Sector SPDR holdings files (GICS). Both are published once per business day.
* **Index, futures, FX-spot and crypto-fallback quotes** come from Yahoo (not on free Finnhub). Futures are continuous front-month contracts; ETF proxies are fund share prices, not commodity prices — both are labelled.
* **FX matrix** uses ECB reference rates (one fixing per business day ~16:00 CET); crosses are computed through USD.
* **Treasury.gov** is slow (~20 s per yearly file); the curve is cached and pre-loaded at startup.
* **ECO release calendar** and FRED search/metadata need `FRED_API_KEY`; without it, series charts still work via FRED's public CSV. FRED gives release dates, not times of day. Finnhub's and FMP's economic calendars are paid-only.
* **MOV (ALL US via FMP)** refreshes at most every 15 minutes to protect the 250/day quota.
* **Bid/ask** comes from Yahoo and is often empty outside market hours.
* London/Tokyo open/closed status uses regular session hours; local holidays are not modelled (NYSE holidays are).
* `Ctrl+1…6` is reserved by some browsers for tab switching — use `Alt+1…6` there.
