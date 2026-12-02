/** Function directory: code, description, example. Components are mapped in functions/index.tsx. */
export type Category = "EQUITY" | "MARKETS" | "TOOLS";

export interface FnDef {
  code: string;
  name: string;
  category: Category;
  needsTicker: boolean;
  /** Optional ticker: "FUNCTION TICKER" is read as a ticker (e.g. "ETF QQQ XLK", "NEWS AAPL"). */
  acceptsTicker?: boolean;
  desc: string;
  example: string;
  args?: string;
}

export const FUNCTIONS: FnDef[] = [
  { code: "DES", name: "Description", category: "EQUITY", needsTicker: true, desc: "Company overview: business, sector, size, valuation multiples, 52w range, shares, float, next earnings", example: "AAPL DES" },
  { code: "Q", name: "Quote", category: "EQUITY", needsTicker: true, desc: "Detailed live quote: last, change, bid/ask, volume vs average, day range, VWAP", example: "MSFT Q" },
  { code: "CH", name: "Chart", category: "EQUITY", needsTicker: true, desc: "Interactive chart: candles/line/area, volume, SMA/EMA/Bollinger/RSI/MACD, compare up to 5, trendlines", example: "AAPL CH 1Y", args: "[1D|5D|1M|6M|YTD|1Y|5Y|MAX] [vs SYM ...]" },
  { code: "FIN", name: "Financials", category: "EQUITY", needsTicker: true, desc: "Income statement, balance sheet, cash flow (annual/quarterly), YoY %, key ratios", example: "AAPL FIN" },
  { code: "EST", name: "Estimates", category: "EQUITY", needsTicker: true, desc: "Analyst EPS/revenue estimates, price targets, recommendations, earnings surprises", example: "NVDA EST" },
  { code: "CMP", name: "Peer Compare", category: "EQUITY", needsTicker: true, desc: "Peer comparison of valuation and growth metrics with editable peer list", example: "MSFT CMP" },
  { code: "OWN", name: "Ownership", category: "EQUITY", needsTicker: true, desc: "Institutional holders (13F) and insider transactions with net buy/sell", example: "AAPL OWN" },
  { code: "FIL", name: "Filings", category: "EQUITY", needsTicker: true, desc: "SEC filings browser with form filters; opens filings in-panel", example: "TSLA FIL" },
  { code: "DIV", name: "Dividends", category: "EQUITY", needsTicker: true, desc: "Dividend history, payout ratio, growth rate", example: "KO DIV" },
  { code: "OPT", name: "Options", category: "EQUITY", needsTicker: true, desc: "Options chain by expiration with IV, OI, Black-Scholes Greeks, ITM highlight", example: "SPY OPT" },
  { code: "EARN", name: "Earnings", category: "EQUITY", needsTicker: true, desc: "Earnings deep-dive: next report (date, before open / after close, consensus), last 12 reports with EPS/revenue surprises, the stock's actual reaction to each, and the options-implied move", example: "NVDA EARN" },
  { code: "ETF", name: "ETF Look-through", category: "EQUITY", needsTicker: false, acceptsTicker: true, desc: "ETF holdings with weights, sector and country breakdown (issuer file or SEC N-PORT); overlap between two ETFs; your PORT exposure looked through into ETF constituents", example: "QQQ ETF", args: "[OTHER ETF for overlap] — e.g. QQQ ETF XLK; plain ETF = my exposure" },
  { code: "STRAT", name: "Options Strategy Builder", category: "EQUITY", needsTicker: true, desc: "Build multi-leg option strategies from the real chain (templates or custom legs): net debit/credit, max profit/loss, breakevens, net Greeks, payoff at expiration and today, model probability of profit; send to a paper account (SIMULATED)", example: "SPY STRAT" },
  { code: "NEWS", name: "News", category: "EQUITY", needsTicker: false, acceptsTicker: true, desc: "Ticker news (newest first); without a ticker: top market headlines", example: "AAPL NEWS" },
  { code: "WM", name: "World Markets", category: "MARKETS", needsTicker: false, desc: "World equity indices by region with % change and last update", example: "WM" },
  { code: "MOV", name: "Movers", category: "MARKETS", needsTicker: false, desc: "Top gainers, losers and most active", example: "MOV" },
  { code: "HEAT", name: "Heatmap", category: "MARKETS", needsTicker: false, desc: "S&P 500 heatmap by sector, sized by market cap, colored by % change", example: "HEAT" },
  { code: "FX", name: "FX Matrix", category: "MARKETS", needsTicker: false, desc: "Major/cross currency matrix", example: "FX" },
  { code: "CRV", name: "Yield Curve", category: "MARKETS", needsTicker: false, desc: "US Treasury curve with 1W/1M/1Y-ago overlays and 2s10s spread", example: "CRV" },
  { code: "CMDTY", name: "Commodities", category: "MARKETS", needsTicker: false, desc: "Energy, metals, ags via futures and ETF proxies (labeled)", example: "CMDTY" },
  { code: "CRYPTO", name: "Crypto", category: "MARKETS", needsTicker: false, desc: "Top coins by market cap", example: "CRYPTO" },
  { code: "MACRO", name: "Macro Dashboard", category: "MARKETS", needsTicker: false, desc: "One-screen US macro dashboard from FRED: inflation, labor, growth, rates & money, stress & sentiment — latest, change, YoY, sparkline, next release", example: "MACRO" },
  { code: "ECO", name: "Economics", category: "MARKETS", needsTicker: false, desc: "Economic release calendar and FRED series browser with charts", example: "ECO CPIAUCSL" },
  { code: "CAL", name: "Earnings Calendar", category: "MARKETS", needsTicker: false, desc: "Earnings calendar for this week and next", example: "CAL" },
  { code: "SCR", name: "Screener", category: "TOOLS", needsTicker: false, desc: "Equity screener (market cap, P/E, yield, sector, growth...), saved screens", example: "SCR" },
  { code: "WL", name: "Watchlists", category: "TOOLS", needsTicker: false, desc: "Unlimited live watchlists with selectable columns", example: "WL" },
  { code: "BACKTEST", name: "Backtester", category: "TOOLS", needsTicker: false, acceptsTicker: true, desc: "Daily-bar backtests on real history: buy & hold, SMA/EMA crossover, RSI, Bollinger, 12-1 momentum rotation, periodic rebalancing; next-open execution with costs; CAGR, Sharpe, Sortino, drawdown, trades vs SPY (SIMULATED)", example: "SPY BACKTEST" },
  { code: "BRIEF", name: "Morning Brief", category: "TOOLS", needsTicker: false, desc: "Daily briefing (on demand and automatically on weekdays): global markets & futures, yields & 2s10s, FX & commodities, your holdings & watchlist moves, earnings, economic releases, news, insider buys & 13F changes, alerts — facts only, saved by date, printable", example: "BRIEF" },
  { code: "SET", name: "Settings", category: "TOOLS", needsTicker: false, desc: "Theme (classic amber, green screen, high contrast, light), font size, density, startup layout, default decimals, time zone, number format, command aliases", example: "SET" },
  { code: "PAPER", name: "Paper Trading", category: "TOOLS", needsTicker: false, desc: "SIMULATED brokerage accounts: positions, working orders, fills blotter, activity, journal, performance vs SPY, settings", example: "PAPER" },
  { code: "TICKET", name: "Order Ticket", category: "TOOLS", needsTicker: true, desc: "SIMULATED order entry: market/limit/stop/stop-limit/trailing, DAY/GTC, brackets (OCO), live preview of cost and buying power", example: "AAPL TICKET" },
  { code: "INST", name: "13F Fund Tracker", category: "TOOLS", needsTicker: false, acceptsTicker: true, desc: "Institutional 13F holdings with quarter-over-quarter changes for tracked funds; with a ticker: which tracked funds hold or changed it", example: "INST", args: "[TICKER for reverse lookup]" },
  { code: "INSD", name: "Insider Feed", category: "TOOLS", needsTicker: false, acceptsTicker: true, desc: "Market-wide SEC Form 4 insider transactions: purchases, sales, filters by $ value, your holdings/watchlists, cluster buys, alerts", example: "INSD" },
  { code: "PORT", name: "Portfolio Ledger", category: "TOOLS", needsTicker: false, desc: "Transaction ledger (buys, sells, dividends, reinvestments, splits, deposits, withdrawals, fees): FIFO or chosen tax lots, realized/unrealized and short/long-term P&L, dividend & split suggestions from real history, time-weighted vs benchmark and money-weighted (IRR) returns, broker CSV import, risk statistics", example: "PORT" },
  { code: "ALRT", name: "Alerts", category: "TOOLS", needsTicker: false, acceptsTicker: true, desc: "Price, day %, 50/200-day MA crosses, volume spikes, 52-week highs/lows, earnings in N days, insider buys, new 13F filings, FRED releases, paper fills — with history and delivery on screen, browser, phone (ntfy) and email", example: "AAPL ALRT" },
  { code: "CORR", name: "Correlation", category: "TOOLS", needsTicker: false, desc: "Correlation matrix of daily returns for a ticker list", example: "CORR AAPL MSFT SPY TLT" },
  { code: "CALC", name: "Calculators", category: "TOOLS", needsTicker: false, desc: "Bond price/YTM/duration/convexity and time-value-of-money", example: "CALC" },
  { code: "HELP", name: "Help", category: "TOOLS", needsTicker: false, desc: "Searchable directory of every function", example: "HELP" },
];

export const FN_BY_CODE = new Map(FUNCTIONS.map((f) => [f.code, f]));
