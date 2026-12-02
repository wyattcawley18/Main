# Atlas Terminal

A keyboard-driven, multi-panel market workstation that runs locally on your machine.
Black screen, amber text, dense tables, a command line in every panel — and every number
tells you where it came from and how fresh it is.

> The name lives in one place: `atlas.config.json` → `app_name`. Change it and restart.

---

## 1. Quick start on Windows (step by step)

1. **Install Python 3.11+** from https://www.python.org/downloads/ — on the first installer screen tick
   **"Add python.exe to PATH"**.
2. **Install Node.js 20+ (LTS)** from https://nodejs.org/ (accept the defaults).
3. **Download Atlas Terminal**: on GitHub open the repository, switch to the branch that contains
   `atlas-terminal/`, click **Code → Download ZIP**, and extract it (e.g. to `Documents\`).
4. Open the extracted folder, then the **`atlas-terminal`** folder, and **double-click `start.bat`**.
5. The first run asks for your API keys one at a time (paste with right-click or Ctrl+V, then Enter —
   or just press Enter to skip one). It then installs everything (a minute or two) and opens
   **http://localhost:8765** in your browser.
6. Keep the black window open while you use the terminal. Close it (or press Ctrl+C) to stop.

Next time, just double-click `start.bat` again — it starts in seconds.

**macOS / Linux:** same steps, but run `./start.sh` in a terminal from the `atlas-terminal` folder.

Start-script options: `--setup` (re-enter API keys), `--no-browser`, `--port 9000`, `--rebuild`,
`--dev` (Vite hot reload on :5173), `--doctor` (check the data libraries, see below).

### If panels show "N/A — Yahoo (yfinance): SystemError …"

That means the Python data libraries on this PC are broken or mismatched (indices, bid/ask, VWAP, 52-week
range and long history come from Yahoo, so they all show N/A). Atlas pins every library to the versions it is
tested with (`backend/requirements.txt`), and checks them each time it starts. To fix:

1. Close Atlas (close the black window, or `python run.py --stop` if you use the desktop shortcut).
2. Delete the **`.venv`** folder inside `atlas-terminal`.
3. Double-click `start.bat` again — the libraries reinstall at the tested versions (a minute or two).

`python run.py --doctor` prints the library versions and runs offline + live Yahoo checks; if one fails it
shows the full error (no keys or personal data are printed). Python 3.12–3.15 on Windows x64 or ARM is
supported (3.11 works on x64).

## 2. API keys (all free)

Your keys live only in the `.env` file next to `start.bat` (git-ignored, never uploaded, never
hard-coded). The first-run prompt fills it for you; you can also edit it in Notepad. Every key is
optional — a function whose provider has no key shows `N/A` with the reason instead of failing.

| Provider | Used for | Free tier (checked Dec 2026) | Sign up | `.env` |
|---|---|---|---|---|
| Finnhub | Quotes, live trade stream, news, earnings calendar, insiders, recommendations, peer metrics | 60 calls/min, WebSocket ≤ 50 symbols | https://finnhub.io/register | `FINNHUB_API_KEY` |
| Financial Modeling Prep | Profiles, statements, estimates, price targets, EOD history, movers | 250 calls/day, US only, ≤5 rows per list | https://site.financialmodelingprep.com/register | `FMP_API_KEY` |
| FRED | Economic release calendar, series search & metadata, MACRO next-release dates (series values work keyless) | 120 calls/min | https://fredaccount.stlouisfed.org/apikeys | `FRED_API_KEY` |
| ntfy.sh (optional) | Phone push for alerts | 250 messages/day (app caps at 200), no account | Install the **ntfy** app (iPhone/Android) and subscribe to a long random topic | `NTFY_TOPIC` |
| Your email provider (optional) | Email alerts | your provider's limits (app caps at 100/day) | Gmail: turn on 2-Step Verification, create an **app password** at myaccount.google.com/apppasswords | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO` |
| CoinGecko (optional) | Crypto monitor | Demo key: 100/min, 10k/month (≈5/min keyless) | https://www.coingecko.com/en/developers/dashboard | `COINGECKO_API_KEY` |
| SEC EDGAR | Filings, XBRL financials, ticker list, 13F holdings (INST), Form 4 insider feed (INSD), N-PORT fund holdings (ETF) | 10 req/s; **requires** your name + email | — | `SEC_USER_AGENT="Your Name you@email.com"` |
| OpenFIGI (optional key) | CUSIP → ticker mapping for 13F holdings | keyless: 25 req/min × 10 CUSIPs; free key: 250 req/min × 100 CUSIPs | https://www.openfigi.com/api | `OPENFIGI_API_KEY` |
| US Treasury, Frankfurter (ECB), State Street SPDR files, Yahoo (yfinance) | Yield curve, FX, S&P 500 members/sectors, SPDR ETF holdings, earnings dates & times, gap-fill | No key | — | — |

**Tip:** copy the key from the provider's dashboard (not a "sandbox" or "webhook" key) and paste only
the key itself — no quotes, no spaces. A brand-new FMP key may need its confirmation email clicked first.

## 3. Using it

* `TICKER FUNCTION` ⏎ — e.g. `AAPL DES`, `MSFT CH 5Y`
* `FUNCTION` ⏎ — runs on the panel's current ticker (or market-wide, e.g. `WM`)
* `TICKER` ⏎ — change ticker, keep the function
* Autocomplete by symbol **or company name**; `Tab` accepts; `↑/↓` history; `Esc` back
* `/` focus command line · `Ctrl+1…6` (or `Alt+1…6`) focus panel · `Ctrl+K` palette · `F1` help
* Click a panel's colored square to put it in a **link group**: panels with the same color share a ticker
* Layout buttons `1 2 4 6` (top right); drag the dividers to resize; **LAYOUTS ▾** saves/loads named layouts
* Hover any number → source, data timestamp, `REAL-TIME` / `DELAYED n m` / `END-OF-DAY`
* Every table: click headers to sort, `−/+` decimals, `CSV` export; arrow keys + Enter navigate rows
* `Ctrl+Shift+←/↑/→/↓` move to the panel in that direction · **RECENT ▾** (top bar) lists the tickers you used last
* **Aliases** (set them up in `SET`): type one name to load a saved layout (e.g. `MYTECH`) or run several commands at once
  (e.g. `MORNING` = `SPY CH 1D; QQQ CH 1D; NEWS` — one command per panel, starting with the current one)
* **SET** (or the SET button, top right): theme (classic amber, green screen, high contrast, light), font size, density,
  layout on startup, default decimals, time zone for timestamps, number format (1,234.56 / 1.234,56 / 1 234,56 / 12,34,567.89 / plain).
  Settings are saved by the server, so every window (browser or app window) uses the same ones

### Functions

| Code | What it does | Example |
|---|---|---|
| **EQUITY** | | |
| DES | Company overview: description, sector, industry, employees, HQ, market cap, EV, P/E, P/B, EV/EBITDA, yield, beta, 52w range, shares out, float, next earnings | `AAPL DES` |
| Q | Detailed quote: last, change, bid/ask, volume vs average, day range, session VWAP | `MSFT Q` |
| CH | Chart 1D–MAX, candles/line/area, volume, SMA/EMA/Bollinger/RSI/MACD, compare ≤5 tickers (% normalised), crosshair readout, trendlines | `AAPL CH 1Y`, `SPY CH 5Y QQQ IWM` |
| FIN | Income statement, balance sheet, cash flow, key ratios; annual/quarterly; 5 or 10 years; YoY %; source AUTO/FMP/SEC | `AAPL FIN`, `MSFT FIN RATIOS` |
| EST | Price-target consensus & upside, recommendation breakdown and trend, annual EPS/revenue estimates, earnings surprises | `NVDA EST` |
| CMP | Peer table (valuation, growth, margins, returns); add/remove peers, saved per ticker | `MSFT CMP` |
| OWN | Top institutional and fund holders (13F), insider transactions, net buy/sell over 3/6/12 months | `AAPL OWN` |
| FIL | SEC filings with form filters and text search; opens the document inside the panel | `TSLA FIL`, `AAPL FIL 10-K` |
| DIV | Dividend history, annual totals, 1/3/5/10-year growth, payout ratio, yield, frequency | `KO DIV` |
| OPT | Options chain by expiration, calls/puts side by side, IV, OI, Black-Scholes Greeks computed locally, ITM shading | `SPY OPT` |
| EARN | Earnings deep-dive: next report date and time (before open / after close) with consensus EPS and revenue; last 12 reports with EPS/revenue actual vs estimate and surprise %; the stock's actual move after each report (session-correct); average and median absolute move; options-implied move for the next report with the strikes and quotes used | `NVDA EARN` |
| ETF | ETF holdings with weights, shares, sector and country breakdown, number of holdings and as-of date (official State Street file, else the latest SEC N-PORT with its lag); overlap between two ETFs; **MY EXPOSURE** looks your PORT positions through into ETF constituents (computed) | `SPY ETF`, `ETF QQQ XLK`, `ETF` |
| NEWS | Ticker news, newest first, with source and timestamp; plain `NEWS` = top market headlines | `AAPL NEWS`, `NEWS` |
| **MARKETS** | | |
| WM | World equity indices by region (Americas / Europe / Asia-Pacific), live, with local session status and last update | `WM` |
| MOV | Top gainers, losers, most active — large/mid caps (Yahoo screens) or all US listings (FMP) with a min-price filter | `MOV` |
| HEAT | S&P 500 treemap by GICS sector, sized by market cap, colored by % change; zoom into a sector | `HEAT` |
| FX | Live majors strip plus a 16-currency cross-rate matrix (ECB reference rates) with 1-day % change | `FX` |
| CRV | US Treasury par curve with 1W/1M/1Y-ago overlays, tenor changes in bp, 2s10s spread history | `CRV` |
| CMDTY | Energy, metals, agriculture: front-month futures and ETF proxies, each labelled | `CMDTY` |
| CRYPTO | Top 100 coins by market cap with 1h/24h/7d change | `CRYPTO` |
| ECO | FRED release calendar (needs FRED key) and a FRED series browser with charts, search, YoY | `ECO`, `ECO UNRATE` |
| MACRO | One-screen US macro dashboard from FRED — inflation, labor, growth, rates & money, stress & sentiment: latest value and date, change vs prior, year-over-year, 2-year sparkline, next scheduled release; click a tile to open it in ECO | `MACRO` |
| CAL | Earnings calendar this/next week with estimates/actuals; filter by day, listing, text | `CAL` |
| **TOOLS** | | |
| SCR | Equity screener: market cap, price, P/E, P/B, yield, revenue growth, margin, ROE, beta, volume, sector, exchange; save screens | `SCR` |
| WL | Unlimited live watchlists with selectable columns | `WL` |
| PORT | **Transaction ledger** (buy, sell, dividend, reinvested dividend, split, deposit, withdrawal, fee): FIFO or chosen tax lots, realized vs unrealized and short- vs long-term P&L, income; dividends and splits suggested from real history for you to confirm; time-weighted return vs SPY or any benchmark and money-weighted return (IRR); CSV import with Fidelity / Schwab / Vanguard / Robinhood presets or your own column mapping, with a preview of rows it couldn't read; live holdings, allocation, sector exposure, beta, Sharpe, drawdown | `PORT` |
| ALRT | Alerts stored in SQLite with a full history: price ≥/≤, day %, 50/200-day moving-average crosses, volume ≥ N× its 3-month average, 52-week highs/lows, earnings within N days for your holdings, insider purchases ≥ $X in your holdings, new 13F filings from a fund, new FRED data releases, paper-order fills. Delivered on screen, as browser notifications, and optionally to your phone (ntfy) and email | `AAPL ALRT` |
| SET | Settings: theme, font size, density, startup layout, default decimals, time zone, number format, command aliases; app name/logo and desktop-app commands shown for reference | `SET` |
| BRIEF | Morning brief, on demand and automatically on weekdays (default 08:30 New York): global markets and US futures, Treasury yields and 2s10s, FX and commodities, your holdings and watchlist (pre-market moves, biggest movers), earnings this week, economic releases today, top news for your holdings, insider buys and 13F changes in your holdings, alerts since the last brief. Facts only, each sourced and timestamped; saved by date; print / PDF view | `BRIEF` |
| CORR | Correlation matrix of daily log returns for a ticker list over 3M–5Y | `CORR AAPL MSFT SPY TLT GLD` |
| CALC | Bond price/YTM/duration/convexity/DV01 and time-value-of-money solver (N, I/Y, PV, PMT, FV) | `CALC` |
| STRAT | Options strategy builder on the real chain: templates (long call/put, covered call, cash-secured put, 4 verticals, straddle, strangle, iron condor, butterfly, calendar) or custom call/put/stock legs on any listed expiration and strike; per-leg bid/ask/price used (mid or natural); net debit/credit, max profit/loss, breakevens, net Greeks, payoff at expiration + "today" curve, model probability of profit; **send to a paper account** as one multi-leg order (SIMULATED) | `SPY STRAT` |
| BACKTEST | Daily-bar backtests on real history: buy & hold, SMA/EMA crossover, RSI mean reversion, Bollinger breakout, 12-1 momentum rotation across a list, periodic rebalancing of custom weights; next-open execution, commission & slippage (bps), long-only or long/short, sizing (all-in, % of equity, fixed $); equity curve vs SPY, CAGR, volatility, Sharpe, Sortino, max drawdown & duration, win rate, average win/loss, exposure, trade list (SIMULATED) | `SPY BACKTEST` |
| PAPER | **SIMULATED** paper-trading accounts (cash or margin): positions, working orders, order history, fills blotter with the quote that caused each fill, activity (dividends, splits), trade journal, performance vs SPY, settings | `PAPER` |
| TICKET | **SIMULATED** order entry: buy / sell / sell short / buy to cover; market, limit, stop, stop-limit, trailing stop ($ or %); DAY/GTC; extended hours (limit only); bracket take-profit + stop-loss (OCO); live preview of price, cost, fees and buying power | `AAPL TICKET` |
| INST | 13F fund tracker: pick a filer from your list or search EDGAR by name/CIK; latest 13F-HR with amendments applied; issuer, class, CUSIP, ticker (OpenFIGI), value, shares, put/call, discretion, % of portfolio, quarter-over-quarter NEW / ADDED / REDUCED / SOLD OUT / UNCHANGED; any past quarter. With a ticker: which of your tracked funds hold it and how they changed | `INST`, `AAPL INST` |
| INSD | Market-wide SEC Form 4 insider feed: insider, role, transaction code, shares, price, value, shares owned after, trade and filing dates; filters for purchases only, min $ value, your holdings/watchlists, cluster buys (3+ insiders in 30 days), derivatives; optional alert on large insider buys in stocks you hold | `INSD`, `NVDA INSD` |
| HELP | Searchable directory of every function with examples (also `F1`) | `HELP` |

### Paper trading rules (PAPER / TICKET)

Everything in PAPER and TICKET is labelled **SIMULATED**; no broker or real money is involved.
* Orders fill **only on real, fresh quotes**: market orders at the ask (buys) / bid (sells); if no fresh bid/ask exists, at the last trade, flagged *"filled at last — no bid/ask"*. Limit and stop orders trigger only when a real quote crosses the price; limits fill at the better of the limit and the current bid/ask.
* A quote older than **2 minutes** while the market is open never fills an order — it keeps working and shows why.
* **Regular session** (09:30–16:00 ET, NYSE holidays and early closes) by default. Orders placed while closed queue for the next session. **Extended hours** (04:00–09:30, 16:00–20:00 ET) are opt-in per order and accept **limit orders only**, priced against pre/post-market prices.
* **DAY** orders expire at the end of their session; **GTC** orders stay working. Bracket exits activate when the entry fills and cancel each other (OCO).
* **No partial fills; immediate settlement; short borrow availability and borrow fees are not modelled.** Whole shares only ($ amounts are converted to whole shares).
* **Cash account:** no shorting or leverage. **Margin account:** Reg T 50% initial (150% total for shorts), maintenance 25% long / 30% short; margin calls are flagged, auto-liquidation only if you enable it in SETTINGS.
* Optional costs: commission per trade/share, SEC Section 31 fee and FINRA TAF on sales (default rates are the 2024 schedules — editable).
* **Corporate actions** from real data: cash dividends are credited on the pay date for shares held at the ex-date (FMP provides pay dates; when only Yahoo's ex-date is available it is credited on the ex-date and says so); short positions are charged the dividend; splits adjust shares, cost basis and open orders.
* Bid/ask comes from Yahoo's free quote, which can reflect a single venue rather than the national best bid/offer — spreads can look wider than at a real broker, and TICKET warns when they are wide.
* The engine runs while Atlas Terminal is running (every ~5 s). Performance history is one equity snapshot per day while it runs.

### Paper options rules (STRAT → PAPER, OPTIONS tab)

* Option quotes are the free OPRA feed via Yahoo, **delayed at least 15 minutes**. A combo fills only during the regular session, only from an option chain fetched within the last 2 minutes, and only when **every** option leg has a two-sided quote. Each fill stores the quotes used and says they are delayed.
* Combos fill **all-or-none at the natural price of each leg** (buy at the ask, sell at the bid). A limit combo fills only when that natural net price reaches your limit — fills at the mid are never assumed, so a mid-priced limit may not fill.
* Requirement per underlying = the worst-case loss at expiration of your option positions: that equals the Reg T requirement for verticals, condors and butterflies (the spread width) and the full cash-secured amount for short puts; 100 long shares cover one short call; a long option only counts as cover if it expires on or after the short. Uncovered short calls need a margin account and use the standard naked formula (20% of the underlying − out-of-the-money amount, minimum 10%, plus the option's value). Cash accounts reserve the requirement from cash; long options have no loan value.
* At expiration positions are **cash-settled at intrinsic value** using the underlying's official close on the expiration date (processed after that close is published). Real equity options settle in shares, and early assignment is not modelled.
* Optional commission per option contract in SETTINGS (default $0).

### Open it like a desktop app (Windows)

After the first normal start, run once:

```
python run.py --install-shortcut
```

This puts an **Atlas Terminal** icon on your Desktop and in the Start menu. It opens the terminal in its own
**Microsoft Edge app window** (no tabs or address bar, own taskbar icon) and starts the server in the background if it isn't
running — no console window. It uses only signed system components (your installed Python and Microsoft Edge, which
Smart App Control allows); no new `.exe` is created.

* `python run.py --stop` stops the background server · `python run.py --remove-shortcut` removes the icons
* `start.bat` keeps working as before (server in a console window + your default browser)
* App name, short name and an optional logo image come from `atlas.config.json` (`"logo": "my-logo.png"`, a file inside the
  app folder); the icon files are generated by `python tools/make_icons.py`

### Alerts on your phone / by email, and starting at login

1. **Phone (free):** install the **ntfy** app, tap *Subscribe to topic* and enter a long random name (for example `atlas-k7f3q9m2x8w4`). Anyone who knows the name can read it, so keep it random. Run `python run.py --setup` and paste it at `NTFY_TOPIC`.
2. **Email (optional):** use an **app password**, never your normal password (Gmail: 2-Step Verification → myaccount.google.com/apppasswords). Run `python run.py --setup` and fill in `SMTP_HOST` (e.g. `smtp.gmail.com`), `SMTP_PORT` (587), `SMTP_USER`, `SMTP_PASSWORD` (typed hidden) and `ALERT_EMAIL_TO`. The password stays in `.env` and is never logged or shown.
3. In **ALRT**, press **TEST** next to each channel, then tick **PHONE** / **EMAIL** on the alerts you want delivered there.
4. **Alerts and the scheduled brief only run while Atlas Terminal is running.** To start it automatically in the background each time you log in to Windows, run once:

   ```
   python run.py --install-autostart
   ```

   This registers a per-user task with Windows' own Task Scheduler (through PowerShell) that runs your installed Python with `run.py --background` — no new .exe, no console window, no browser; output goes to `data\autostart.log`. Remove it with `python run.py --remove-autostart`.

## 4. Data honesty rules

* Every value carries `{source, fetched_at, as_of, freshness}` and shows it on hover.
* Freshness is computed from the data's **own timestamp** and the exchange calendar:
  `REAL-TIME` (≤ 90 s old while the market is open), `DELAYED n m`, or `END-OF-DAY`.
* Nothing is estimated or filled in. Missing values render as `N/A` with the reason
  (no key, not on your plan, rate limited, not reported, symbol not found).
* Derived numbers (ratios, VWAP, EBITDA, FCF, Greeks, portfolio statistics, correlations, FX crosses,
  YTD-derived quarters) are computed locally **from reported data** and say so, with the formula, on hover.
* If every provider fails but an older cached copy exists, it is shown marked **STALE**
  with the failure reason.

## 5. Architecture

```
backend/app/
  core/        cache (memory + SQLite, single-flight, stale-while-revalidate, stale-on-error, negative cache),
               rate limits (token bucket + persistent daily quota), market calendars & freshness, SQLite,
               HTTP error translation + rejected-key circuit breaker, provider health
  providers/   one module per source (finnhub, fmp, sec, yahoo, treasury, frankfurter, coingecko, fred, ssga)
               behind per-data-type interfaces (providers/base.py)
  services/    per-function logic choosing provider chains (swap sources here without touching the UI)
  routers/     REST API      /ws  live quote hub (Finnhub WebSocket + budgeted polling) + alert engine
frontend/src/
  core/        store (panels, links, history), command parser, fuzzy search, live socket, indicators,
               treemap, bond/TVM maths
  components/  workspace, panel, command line, virtualised data table, tooltips, palette, layouts
  functions/   one module per function code
```

Cache TTLs: quotes 5 s · intraday history 60 s · daily history 12 h · fundamentals 24 h · filings 6 h ·
news 5 min · FX/curve 1 h · crypto 60 s · options 5 min. Entries ≥ 10 min persist in SQLite
(`data/atlas.sqlite3`), so restarts don't burn the FMP daily quota. Watchlists, layouts, positions,
alerts and saved screens live in the same database.

## 6. Tests

```bash
.venv/bin/python -m pytest backend/tests        # Windows: .venv\Scripts\python -m pytest backend\tests
cd frontend && npm test
```

`python run.py --doctor` checks the installed data stack (pandas / numpy / dateutil / yfinance) offline and
against Yahoo live.

The backend suite never touches the network (HTTP is mocked) and covers rate limiting, fallback,
missing-data, stale/negative caching, every provider's error handling, and each function's data layer.

## 7. Known data limitations

* **Finnhub free** has no index, futures or FX quotes and no candles; those come from Yahoo (yfinance) and are labelled as such.
* **FMP free** allows 250 calls/day and returns at most 5 rows per list (statements, earnings, dividends); its screener and economic calendar are paid-only. The app counts calls and stops at 240.
* **FIN** switches to **SEC XBRL** (as filed, 10+ years) beyond 5 periods. SEC quarterly figures that are only filed year-to-date are derived by subtracting consecutive YTD values and are labelled "derived".
* **Yahoo (yfinance)** is unofficial and may throttle; it fills gaps the free tiers don't cover (indices, futures, FX spot, bid/ask, volume, intraday & >5-year history, options, 13F top holders, full dividend history, the screener) and acts as a fallback.
* **SCR** uses Yahoo's server-side equity screener (US listings) because FMP's is paid-only.
* **OPT** quotes are delayed ≥ 15 min. Greeks use Black-Scholes-Merton (European exercise) with each contract's implied volatility, the Treasury yield at that maturity, and the TTM dividend yield (0 if unavailable — stated in the panel). US equity options are American-style, so early-exercise value is not modelled.
* **PORT risk statistics** (HOLDINGS tab) are a hypothetical backtest holding today's share counts constant over the period; Sharpe uses the 3-month T-bill as the risk-free rate.
* **PORT ledger**: positions are rebuilt from your transactions, so edits and deletions happen in the TRANSACTIONS tab. Short selling is not supported in the ledger. Positions from the earlier PORT list were turned into opening buys; those without a purchase date are marked "date unknown" (holding term N/A) rather than given an invented date. Long-term = held more than 365 days — a rule of thumb, not tax advice; wash sales and other tax rules are not modelled.
* **PORT cash** is tracked once you record deposits/withdrawals. Without them, buys count as money put in and sales and cash dividends as money taken out, for the return calculations.
* **PORT performance**: time-weighted return chains daily returns from closing prices (split-adjusted history converted back to the share counts held each day); a day without a price for a holding is skipped, never filled in. The benchmark is total return (dividends reinvested). Dividends you haven't recorded aren't in your return — use SUGGESTIONS.
* **Dividend suggestions** use Yahoo's full ex-date history; pay dates come from FMP only for the latest ~5 payments, so older suggestions use the ex-date as the transaction date and say so. "Reinvested" uses the real closing price on that date.
* **CSV import presets** follow the column names in those brokers' standard exports; brokers change them occasionally — if yours differ, map the columns yourself. Rows the importer can't read are listed with the reason and are not imported; re-importing the same file skips rows already imported.
* **ALRT** alerts run **only while Atlas Terminal is running** (see "starting at login" above): price alerts every ~5 s; volume every 2 min (Yahoo quote); moving averages and 52-week levels use the previous sessions' daily history; earnings (Finnhub calendar) and 13F filings (SEC) every 6 h; FRED releases every 2 h. New 13F and FRED alerts only fire for filings/data that appear after you create them. Each event is recorded once. Browser notifications need permission (button in ALRT).
* **ntfy.sh** limits free use to 250 messages/day per IP (Atlas stops at 200) and may refuse shared cloud IPs; topic names are public — use a long random one. Email is capped at 100/day by Atlas; your provider may have its own limits.
* **BRIEF** contains only data with sources and times — no commentary. "Economic releases today" needs `FRED_API_KEY`. News covers your first 8 holdings (Finnhub rate limits). The scheduled brief is created only if Atlas Terminal is running at or after the set time on a weekday.
* **Institutional holders in OWN** are Yahoo's top 10; **INST** reads the complete 13F filings from SEC EDGAR.
* **13F (INST)** are quarter-end snapshots filed **up to 45 days later** — positions may have changed since. They cover long US-listed equities, listed options and convertibles only (no shorts, cash, bonds or most non-US holdings). Values before 3 Jan 2023 were reported in thousands of dollars and are converted. Amendments are applied in filing order (RESTATEMENT replaces the report, NEW HOLDINGS adds to it). Some filers (e.g. Vanguard since 2026) file **13F-NT** notices instead, meaning other managers report their holdings — INST says so rather than showing an old quarter as current.
* **CUSIP → ticker** mapping uses OpenFIGI (non-US issuers' CINS codes are looked up as CINS) and is cached in SQLite; "no listing found" answers are re-checked monthly. Without a key a very large filer (Vanguard, BlackRock: 4,000+ positions) takes ~15–20 min to map fully in the background; the largest positions are mapped first, and unmapped rows show "ticker N/A" (CUSIPs with no US listing stay N/A). A free `OPENFIGI_API_KEY` makes this ~10× faster.
* **`AAPL INST`** searches only the funds in your tracked list; it matches by CUSIP→ticker, or by normalised issuer name when the CUSIP isn't mapped yet (labelled in the "Matched by" column).
* **INSD** collects Form 4 filings while Atlas Terminal runs: the SEC live feed every 2 minutes plus a backfill of the last 3 business days from SEC daily indexes (~3 requests/s, well inside SEC's 10/s). Coverage starts the first time you run it and grows from there; the SEC publishes each day's index only after the day ends, so today comes from the live feed. Filings that fail to download or parse are counted (hover the coverage line) and never guessed. Values are shares × price as reported; awards, gifts and withholding often have no price and show N/A.
* **EARN** report dates and times come from Yahoo's earnings calendar (12+ reports), merged with Finnhub (last and next report, with revenue and before-open/after-close timing) and FMP (5 most recent reports with revenue). Older reports therefore show revenue as N/A. When sources disagree on the next date, EARN shows both. A report whose announcement time isn't published gets no price move (the reaction session can't be chosen) rather than a guess.
* **EARN price moves** use split-adjusted daily closes: before-open and during-hours reports compare the previous close with the report-day close; after-close reports compare the report-day close with the next trading day's close. Dividends are not added back.
* **EARN implied move** = (ATM call mid + ATM put mid) ÷ spot for the first listed expiration that includes the reaction day. Option quotes are delayed ≥ 15 min (and are the last session's quotes when the market is closed). If either ATM contract has no two-sided quote, a crossed quote, or no trade for 3+ days, it shows N/A with the reason. When the first expiration is more than a week after the report, the straddle also prices ordinary movement — EARN flags it as an upper bound.
* **ETF holdings**: only State Street (SPDR funds such as SPY, XLK, MDY, DIA) allows automated downloads of its daily holdings file. iShares, Invesco and Vanguard block them, so those funds (QQQ, VOO, IVV, …) use the fund's latest public **SEC N-PORT** filing: quarter-end holdings published ~60 days later — the as-of date and lag are always shown. Funds not in SEC's fund list (and without a SPDR file) show N/A.
* **ETF sectors** are GICS from the Select Sector SPDR files for S&P 500 members; for up to 15 other large holdings, Yahoo's profile sector (Morningstar scheme, shown under the matching GICS name); the rest is "Unclassified". **Countries** come only from N-PORT (State Street's file has no country column).
* **ETF overlap** = Σ min(weight in A, weight in B) over holdings in both (matched by CUSIP, else ticker). Holdings snapshots of different dates are compared as they are, with a warning.
* **MY EXPOSURE** multiplies each PORT ETF position's value by its holdings' weights (latest snapshot per ETF) and adds direct positions; cash, derivatives and unmapped holdings inside ETFs are shown separately.
* **MACRO** shows FRED's latest published values (revised data replace earlier vintages). Change = latest − prior observation; YoY = vs the observation about a year earlier — as a % change for index/level series and as a difference (percentage points/points) for rates, spreads, unemployment and VIX. Sparklines are real observations (thinned for drawing, never interpolated). **Next release dates need `FRED_API_KEY`**; without it they show N/A (values and charts still work via FRED's public CSV). The 28 series are pre-loaded at startup and cached for 12 h.
* **Insider-buy alerts** are off by default; when on, they fire only for open-market purchases (code P) at or above your minimum in symbols held in PORT or a paper account, and only for filings arriving live (not the backfill).
* **Price targets / estimates** for some small caps are not covered by the FMP free plan — shown as N/A with FMP's reason.
* **Peer metrics** cost one Finnhub call per peer (60/min); CMP fills in progressively on first load, then is cached for 6 h.
* **S&P 500 members** come from State Street's daily SPY holdings file; **sectors** from the 11 Select Sector SPDR holdings files (GICS). Both are published once per business day.
* **Futures** are continuous front-month contracts; **ETF proxies** are fund share prices, not commodity prices — both labelled.
* **FX matrix** uses ECB reference rates (one fixing per business day ~16:00 CET); crosses are computed through USD.
* **Treasury.gov** is slow (~20 s per yearly file); the curve is cached and pre-loaded at startup. If Treasury.gov's download is unavailable (its CSV address stopped working in Dec 2026), the same par yields are taken from the Federal Reserve's H.15 release on FRED (no key) and labelled as such; H.15 has no 2- and 4-month tenors, which then show N/A.
* **STRAT** uses the delayed option chain (≥15 min); outside market hours the bid/ask are the last session's, often wide — compare MID and NATURAL. "Today" curves and Greeks use Black-Scholes-Merton (European exercise) with each leg's own implied volatility. Probability of profit is a lognormal model using the implied volatility of the leg nearest the money — a model estimate, not a forecast. Calendars/diagonals show only the "today" curve. Templates use only strikes listed for both calls and puts, with equal wing widths.
* **BACKTEST** uses Yahoo's daily history (any length; FMP first for split-adjusted runs of 5 years or less). Unadjusted mode excludes dividends; "adjusted prices" uses Yahoo's dividend-adjusted close (total return). Tickers are today's (survivorship bias); multi-ticker runs start when all tickers have data. No borrow costs, margin interest, taxes or partial fills. Sharpe/Sortino use the average 3-month T-bill rate (FRED DTB3) over the period. The SPY benchmark is buy-and-hold on the same price basis without costs.
* **ECO release calendar** and FRED search/metadata need `FRED_API_KEY`; without it, series charts still work via FRED's public CSV. FRED gives release dates, not times of day.
* **MOV (ALL US via FMP)** refreshes at most every 15 minutes to protect the daily quota.
* **Bid/ask** comes from Yahoo and is often empty outside market hours.
* **Finnhub WebSocket** streams real-time trades for up to 50 symbols; beyond that (and for indices/FX/crypto) quotes refresh every 5 s by polling.
* London/Tokyo and other non-US open/closed status uses regular session hours; local holidays are not modelled (NYSE holidays are).
* `Ctrl+1…6` is reserved by some browsers for tab switching — use `Alt+1…6` there. `F1` may open browser help in some browsers — `HELP` or the `?` button always works.
