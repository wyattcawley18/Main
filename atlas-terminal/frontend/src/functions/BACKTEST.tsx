import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, LineSeries, createChart, type Time } from "lightweight-charts";
import { chartColors } from "../core/chartTheme";
import { post } from "../core/api";
import { cls, fmt, fmtChg } from "../core/format";
import { DataTable, type Col } from "../components/DataTable";
import { Loading } from "../components/Status";
import type { FnProps } from ".";

interface Stats {
  start: string; end: string; initial: number; final: number; total_return_pct: number; cagr_pct: number; vol_pct: number | null;
  sharpe: number | null; sortino: number | null; max_drawdown_pct: number; max_dd_peak: string; max_dd_trough: string; max_dd_duration_days: number;
  trades: number; open_trades: number; win_rate_pct: number | null; avg_win: number | null; avg_loss: number | null; exposure_pct: number; rf_annual_pct: number | null;
}
interface Trade { symbol: string; side: string; entry_date: string; entry_price: number; exit_date: string | null; exit_price: number | null; qty: number; pnl: number; fees: number; return_pct: number | null; open?: boolean; unrealized?: number }
interface Result {
  name: string; stats: Stats; benchmark_stats: Stats | null; benchmark_na: string | null; benchmark_label: string;
  curve: [string, number][]; benchmark: [string, number][] | null; trades: Trade[]; trades_total: number;
  rf_note: string; notes: string[]; warnings: string[]; sources: Record<string, { source: string; as_of?: string }>;
  config: { adjusted: boolean };
}

const STRATS: [string, string, boolean][] = [
  ["buy_hold", "Buy and hold", false], ["sma_cross", "SMA crossover", false], ["ema_cross", "EMA crossover", false], ["rsi", "RSI mean reversion", false],
  ["bollinger", "Bollinger breakout", false], ["momentum", "12-1 momentum rotation", true], ["rebalance", "Periodic rebalancing", true],
];
const DEFAULT_PARAMS: Record<string, Record<string, number | string>> = {
  sma_cross: { fast: 50, slow: 200 }, ema_cross: { fast: 20, slow: 50 }, rsi: { period: 14, lower: 30, upper: 70, exit: 50 },
  bollinger: { period: 20, k: 2 }, momentum: { lookback: 252, skip: 21, top_n: 2 }, rebalance: { freq: "quarterly" },
};
const pct = (v: number | null | undefined, d = 2) => (v == null ? "N/A" : `${fmt(v, d)}%`);
const num = (v: number | null | undefined) => (v == null ? "N/A" : fmt(v, 2));

export default function BACKTEST({ ticker }: FnProps) {
  const [strategy, setStrategy] = useState("sma_cross");
  const multi = STRATS.find((s) => s[0] === strategy)![2];
  const [tickers, setTickers] = useState(ticker ?? "SPY");
  const [years, setYears] = useState(10);
  const [capital, setCapital] = useState(100000);
  const [comm, setComm] = useState(1);
  const [slip, setSlip] = useState(2);
  const [ls, setLs] = useState(false);
  const [adjusted, setAdjusted] = useState(true);
  const [sizing, setSizing] = useState<"all_in" | "fixed" | "pct">("all_in");
  const [sizeVal, setSizeVal] = useState(100);
  const [params, setParams] = useState<Record<string, number | string>>(DEFAULT_PARAMS.sma_cross);
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (ticker && !multi) setTickers(ticker); }, [ticker]);
  useEffect(() => {
    setParams(DEFAULT_PARAMS[strategy] ?? {});
    if (strategy === "momentum" && tickers.split(/[,\s]+/).filter(Boolean).length < 2) setTickers("SPY, QQQ, IWM, EFA, TLT, GLD");
    if (strategy === "rebalance" && tickers.split(/[,\s]+/).filter(Boolean).length < 2) { setTickers("SPY, TLT"); setWeights({ SPY: 60, TLT: 40 }); }
    if (!["momentum", "rebalance"].includes(strategy) && tickers.includes(",")) setTickers(ticker ?? "SPY");
  }, [strategy]);
  const list = tickers.toUpperCase().split(/[,\s]+/).filter(Boolean);

  const runIt = async () => {
    setBusy(true);
    setErr(null);
    try {
      const p = strategy === "rebalance" ? { ...params, weights: Object.fromEntries(list.map((t) => [t, weights[t] ?? 0])) } : params;
      setRes(await post<Result>("/api/backtest", { strategy, tickers: list, years, capital, commission_bps: comm, slippage_bps: slip, long_short: ls, adjusted,
        sizing: { kind: sizing, value: sizeVal }, params: p }));
    } catch (e: any) {
      setErr(e.message);
      setRes(null);
    } finally {
      setBusy(false);
    }
  };
  const P = (k: string, label: string, tip?: string) => (
    <label key={k} data-tip={tip}><span className="muted">{label} </span>
      <input className="inp" style={{ width: 52 }} value={params[k] ?? ""} onChange={(e) => setParams({ ...params, [k]: Number(e.target.value) })} />
    </label>
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <span className="tag stale" data-tip="Backtests are SIMULATED on historical prices. Past performance does not guarantee future results.">SIMULATED</span>
        <select className="inp" value={strategy} onChange={(e) => setStrategy(e.target.value)}>{STRATS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>
        <span className="muted">{multi ? "tickers" : "ticker"}</span>
        <input className="inp" style={{ width: multi ? 220 : 70 }} value={tickers} onChange={(e) => setTickers(e.target.value.toUpperCase())} onKeyDown={(e) => e.key === "Enter" && runIt()} />
        <span className="muted">period</span>
        <select className="inp" value={years} onChange={(e) => setYears(Number(e.target.value))}>
          {[1, 3, 5, 10, 15, 20, 30].map((y) => <option key={y} value={y}>{y}Y</option>)}
        </select>
        <span className="muted">capital $</span><input className="inp" style={{ width: 80 }} value={capital} onChange={(e) => setCapital(Number(e.target.value) || 0)} />
        <span className="muted" data-tip="Commission as basis points of each trade's value">comm bps</span><input className="inp" style={{ width: 40 }} value={comm} onChange={(e) => setComm(Number(e.target.value) || 0)} />
        <span className="muted" data-tip="Slippage: buys fill this many bps above the open, sells below">slip bps</span><input className="inp" style={{ width: 40 }} value={slip} onChange={(e) => setSlip(Number(e.target.value) || 0)} />
        <select className="inp" value={sizing} onChange={(e) => setSizing(e.target.value as any)} data-tip="Position size at each entry">
          <option value="all_in">all-in</option><option value="pct">% of equity</option><option value="fixed">fixed $</option>
        </select>
        {sizing !== "all_in" && <input className="inp" style={{ width: 70 }} value={sizeVal} onChange={(e) => setSizeVal(Number(e.target.value) || 0)} />}
        <label><input type="checkbox" checked={ls} onChange={(e) => setLs(e.target.checked)} /> long/short</label>
        <label data-tip="Adjusted = total return (dividends reinvested via Yahoo's adjusted close). Unchecked = split-adjusted prices, dividends excluded."><input type="checkbox" checked={adjusted} onChange={(e) => setAdjusted(e.target.checked)} /> adjusted prices (incl. dividends)</label>
      </div>
      <div className="toolbar" style={{ position: "static" }}>
        <span className="label">PARAMETERS</span>
        {(strategy === "sma_cross" || strategy === "ema_cross") && <>{P("fast", "fast")}{P("slow", "slow")}</>}
        {strategy === "rsi" && <>{P("period", "period")}{P("lower", "buy below", "Long entry when RSI falls below")}{P("upper", "short above", "Short entry (long/short only) when RSI rises above")}{P("exit", "exit at", "Close when RSI crosses back through this level")}</>}
        {strategy === "bollinger" && <>{P("period", "period")}{P("k", "k σ")}</>}
        {strategy === "momentum" && <>{P("lookback", "lookback days", "12 months ≈ 252 trading days")}{P("skip", "skip days", "Skip the most recent month (≈21 days)")}{P("top_n", "hold top N")}<span className="muted">rebalanced monthly</span></>}
        {strategy === "rebalance" && (
          <>
            <select className="inp" value={params.freq as string} onChange={(e) => setParams({ ...params, freq: e.target.value })}>
              <option value="monthly">monthly</option><option value="quarterly">quarterly</option><option value="annual">annual</option>
            </select>
            {list.map((t) => (
              <label key={t}><span className="muted">{t} %</span><input className="inp" style={{ width: 44 }} value={weights[t] ?? ""} onChange={(e) => setWeights({ ...weights, [t]: Number(e.target.value) || 0 })} /></label>
            ))}
          </>
        )}
        {strategy === "buy_hold" && <span className="muted">none</span>}
        <button className="btn sm on" style={{ marginLeft: "auto" }} onClick={runIt} disabled={busy}>{busy ? "RUNNING…" : "RUN BACKTEST"}</button>
      </div>
      <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
        {err && <div className="err">{err}</div>}
        {busy && !res && <Loading what="backtest (downloads daily history the first time)" />}
        {!res && !busy && !err && <div className="empty">Choose a strategy and press RUN BACKTEST. Trades execute at the next day's open after each signal.</div>}
        {res && <Output r={res} />}
      </div>
    </div>
  );
}

function Output({ r }: { r: Result }) {
  const s = r.stats, b = r.benchmark_stats;
  const rows: [string, (x: Stats) => string, string][] = [
    ["Period", (x) => `${x.start} → ${x.end}`, ""],
    ["Final value", (x) => `$${fmt(x.final)}`, ""],
    ["Total return", (x) => pct(x.total_return_pct), ""],
    ["CAGR", (x) => pct(x.cagr_pct), "(final ÷ initial)^(365.25 ÷ days) − 1"],
    ["Volatility (ann.)", (x) => pct(x.vol_pct), "stdev of daily returns × √252"],
    ["Sharpe", (x) => num(x.sharpe), `mean daily excess return ÷ stdev × √252; ${r.rf_note}`],
    ["Sortino", (x) => num(x.sortino), "mean daily excess return ÷ downside deviation × √252"],
    ["Max drawdown", (x) => `${pct(x.max_drawdown_pct)} (${x.max_dd_peak} → ${x.max_dd_trough})`, "largest peak-to-trough fall of the equity curve"],
    ["Longest drawdown", (x) => `${x.max_dd_duration_days} days`, "calendar days from a peak until it was regained (or the end)"],
  ];
  const cols: Col<Trade>[] = useMemo(() => [
    { key: "symbol", label: "Ticker", kind: "text", width: 66 },
    { key: "side", label: "Side", kind: "text", width: 52 },
    { key: "entry_date", label: "Entry", kind: "text", width: 88 },
    { key: "entry_price", label: "Entry px", kind: "price", width: 80, tip: () => "average fill incl. slippage" },
    { key: "exit_date", label: "Exit", kind: "text", width: 88, render: (t) => (t.open ? <span className="muted">open</span> : <span>{t.exit_date}</span>) },
    { key: "exit_price", label: "Exit px", kind: "price", width: 80 },
    { key: "qty", label: "Shares", kind: "int", width: 80 },
    { key: "pnl", label: "P&L $", kind: "chg", width: 96, color: true, render: (t) => <span className={cls(t.open ? t.pnl + (t.unrealized ?? 0) : t.pnl)}>{fmtChg(t.open ? t.pnl + (t.unrealized ?? 0) : t.pnl)}{t.open ? " (open)" : ""}</span>, tip: (t) => `after $${fmt(t.fees)} commission` },
    { key: "return_pct", label: "Return %", kind: "pct", width: 80, color: true },
  ], []);
  return (
    <div className="pad">
      {r.warnings.map((w) => <div key={w} className="warn">⚠ {w}</div>)}
      {r.notes.map((n) => <div key={n} className="muted">{n}</div>)}
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 6 }}>
        <table className="legs-table" style={{ minWidth: 420 }}>
          <thead><tr><th /><th className="num">{r.name} (SIMULATED)</th><th className="num">{r.benchmark_label}</th></tr></thead>
          <tbody>
            {rows.map(([label, f, tip]) => (
              <tr key={label} data-tip={tip ? `computed: ${tip}` : undefined}>
                <td className="muted">{label}</td><td className="num label">{f(s)}</td><td className="num">{b ? f(b) : <span className="na" data-tip={r.benchmark_na ?? ""}>N/A</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <table className="legs-table" style={{ minWidth: 260 }}>
          <tbody>
            <tr><td className="muted">Closed trades</td><td className="num">{s.trades}{s.open_trades ? ` (+${s.open_trades} open)` : ""}</td></tr>
            <tr><td className="muted">Win rate</td><td className="num">{pct(s.win_rate_pct, 1)}</td></tr>
            <tr><td className="muted">Average win</td><td className="num up">{s.avg_win == null ? "N/A" : `$${fmt(s.avg_win)}`}</td></tr>
            <tr><td className="muted">Average loss</td><td className="num down">{s.avg_loss == null ? "N/A" : `$${fmt(s.avg_loss)}`}</td></tr>
            <tr data-tip="share of days with a position"><td className="muted">Exposure</td><td className="num">{pct(s.exposure_pct, 1)}</td></tr>
            <tr data-tip={r.rf_note}><td className="muted">Risk-free (avg T-bill)</td><td className="num">{pct(s.rf_annual_pct)}</td></tr>
          </tbody>
        </table>
      </div>
      <EquityChart curve={r.curve} bench={r.benchmark} label={r.name} benchLabel={r.benchmark_label} />
      <div className="muted" style={{ fontSize: 10 }}>
        Prices: {Object.entries(r.sources).map(([k, m]) => `${k} ${m.source}`).join(" · ")} · {r.config.adjusted ? "total-return adjusted" : "split-adjusted, dividends excluded"}
      </div>
      <div style={{ height: 300, marginTop: 6 }}>
        <DataTable rows={r.trades} cols={cols} rowKey={(t, i) => `${t.symbol}-${t.entry_date}-${i}`} filename="backtest-trades"
          footer={<span className="muted">{r.trades_total > r.trades.length ? `showing the last ${r.trades.length} of ${r.trades_total} trades` : `${r.trades_total} trades`} · SIMULATED</span>} />
      </div>
    </div>
  );
}

function EquityChart({ curve, bench, label, benchLabel }: { curve: [string, number][]; bench: [string, number][] | null; label: string; benchLabel: string }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!host.current) return;
    const c = createChart(host.current, {
      height: 260, autoSize: true,
      layout: { background: { type: ColorType.Solid, color: chartColors().bg }, textColor: chartColors().text, fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 11 },
      grid: { vertLines: { color: chartColors().grid }, horzLines: { color: chartColors().grid } },
      rightPriceScale: { borderColor: chartColors().border }, timeScale: { borderColor: chartColors().border },
    });
    c.addSeries(LineSeries, { color: "#ffa62b", lineWidth: 2, title: `${label} (SIMULATED)` }).setData(curve.map(([d, v]) => ({ time: d as Time, value: v })));
    if (bench) c.addSeries(LineSeries, { color: "#8a949e", lineWidth: 1, title: benchLabel }).setData(bench.map(([d, v]) => ({ time: d as Time, value: v })));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [curve, bench]);
  return <div ref={host} style={{ height: 260, marginTop: 8, border: "1px solid var(--line)" }} />;
}
