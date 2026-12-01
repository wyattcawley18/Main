import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, LineSeries, createChart, type Time } from "lightweight-charts";
import { del, invalidate, patch, post } from "../core/api";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtBig, fmtChg, fmtPct, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Lot {
  id: number;
  symbol: string;
  qty: number;
  cost: number;
  opened: string | null;
  last: number | null;
  change: number | null;
  change_pct: number | null;
  meta: Meta | null;
  quote_error: string | null;
  market_value: number | null;
  cost_basis: number;
  pnl: number | null;
  pnl_pct: number | null;
  day_pnl: number | null;
  sector: string | null;
}
interface Resp {
  portfolio: string;
  portfolios: string[];
  lots: Lot[];
  holdings: { symbol: string; market_value: number; weight: number | null; sector: string | null }[];
  sectors: { sector: string; value: number; weight: number | null }[];
  totals: { market_value: number; cost_basis: number; pnl: number | null; pnl_pct: number | null; day_pnl: number; day_pnl_pct: number | null; unpriced: string[] };
}
interface Risk {
  beta: number | null;
  correlation: number | null;
  sharpe: number | null;
  ann_return_pct: number;
  ann_vol_pct: number;
  bench_ann_return_pct: number;
  bench_ann_vol_pct: number;
  risk_free: number | null;
  risk_free_source: string;
  drawdown: { max_drawdown_pct: number; peak: string; trough: string };
  bench_drawdown: { max_drawdown_pct: number; peak: string; trough: string };
  start: string;
  end: string;
  observations: number;
  excluded: Record<string, string>;
  curve: { date: string; portfolio: number; benchmark: number }[];
  method: string;
}

const PIE = ["#ffa62b", "#3fd0e0", "#e05ce0", "#22d36b", "#4c8dff", "#f2e94e", "#ff8c69", "#9b8cff", "#8a949e", "#5fd3a1", "#d4a5ff", "#ff5c8a"];

function Pie({ items }: { items: { label: string; value: number }[] }) {
  const total = items.reduce((a, b) => a + b.value, 0);
  let acc = 0;
  const R = 48;
  return (
    <svg viewBox="-55 -55 110 110" width={130} height={130}>
      {items.map((it, i) => {
        const a0 = (acc / total) * Math.PI * 2;
        acc += it.value;
        const a1 = (acc / total) * Math.PI * 2;
        const large = a1 - a0 > Math.PI ? 1 : 0;
        const p = items.length === 1
          ? `M ${R} 0 A ${R} ${R} 0 1 1 ${-R} 0 A ${R} ${R} 0 1 1 ${R} 0`
          : `M 0 0 L ${R * Math.sin(a0)} ${-R * Math.cos(a0)} A ${R} ${R} 0 ${large} 1 ${R * Math.sin(a1)} ${-R * Math.cos(a1)} Z`;
        return <path key={it.label} d={p} fill={PIE[i % PIE.length]} stroke="#000" strokeWidth={0.6}><title>{`${it.label}: ${((it.value / total) * 100).toFixed(1)}%`}</title></path>;
      })}
    </svg>
  );
}

export default function PORT({ panel }: FnProps) {
  const [pf, setPf] = useState("Main");
  const [period, setPeriod] = useState("1Y");
  const { data, error, loading, reload } = useApi<Resp>(`/api/port?portfolio=${encodeURIComponent(pf)}`, 60000);
  const hasLots = !!data?.lots.length;
  const risk = useApi<Risk>(hasLots ? `/api/port/risk?portfolio=${encodeURIComponent(pf)}&period=${period}` : null);
  const [form, setForm] = useState({ symbol: "", qty: "", cost: "", opened: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const setTicker = useStore((s) => s.setTicker);
  const syms = useMemo(() => Array.from(new Set(data?.lots.map((l) => l.symbol) || [])), [data]);
  const live = useLiveQuotes(syms);
  const chartEl = useRef<HTMLDivElement>(null);

  // live-update lot values from the quote stream
  const lots = useMemo(
    () =>
      (data?.lots || []).map((l) => {
        const q = live[l.symbol];
        if (!q?.data || q.data.last == null) return l;
        const mv = l.qty * q.data.last;
        return { ...l, last: q.data.last, change: q.data.change, change_pct: q.data.change_pct, meta: q.meta ?? l.meta, market_value: mv, pnl: mv - l.cost_basis, pnl_pct: l.cost_basis ? ((mv - l.cost_basis) / Math.abs(l.cost_basis)) * 100 : null, day_pnl: q.data.change != null ? l.qty * q.data.change : l.day_pnl };
      }),
    [data, live],
  );
  const totals = useMemo(() => {
    const priced = lots.filter((l) => l.market_value != null);
    const mv = priced.reduce((a, l) => a + (l.market_value || 0), 0);
    const cb = priced.reduce((a, l) => a + l.cost_basis, 0);
    const day = priced.reduce((a, l) => a + (l.day_pnl || 0), 0);
    return { mv, cb, pnl: mv - cb, pnlPct: cb ? ((mv - cb) / Math.abs(cb)) * 100 : null, day, dayPct: mv - day ? (day / (mv - day)) * 100 : null };
  }, [lots]);

  useEffect(() => {
    const r = risk.data;
    if (!r || !chartEl.current) return;
    const c = createChart(chartEl.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "#000" }, textColor: "#8a949e", fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 10 },
      grid: { vertLines: { color: "#11161b" }, horzLines: { color: "#11161b" } },
      rightPriceScale: { borderColor: "#222a33" },
      timeScale: { borderColor: "#222a33" },
    });
    c.addSeries(LineSeries, { color: "#ffa62b", lineWidth: 2, title: "Portfolio" }).setData(r.curve.map((p) => ({ time: p.date as Time, value: p.portfolio })));
    c.addSeries(LineSeries, { color: "#8a949e", lineWidth: 1, title: "SPY" }).setData(r.curve.map((p) => ({ time: p.date as Time, value: p.benchmark })));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [risk.data]);

  if (loading && !data) return <Loading what="portfolio" />;
  if (error && !data) return <ErrorBox error={error} what="portfolio" />;
  if (!data) return null;

  const add = async () => {
    try {
      await post("/api/port/positions", { portfolio: pf, symbol: form.symbol.toUpperCase().trim(), qty: Number(form.qty), cost: Number(form.cost), opened: form.opened || null });
      setForm({ symbol: "", qty: "", cost: "", opened: "" });
      setMsg(null);
      invalidate("/api/port");
      reload();
      risk.reload();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const removeLot = async (id: number) => {
    await del(`/api/port/positions/${id}`);
    invalidate("/api/port");
    reload();
    risk.reload();
  };
  const editLot = async (l: Lot) => {
    const q = prompt(`Quantity for ${l.symbol}`, String(l.qty));
    if (q === null) return;
    const c = prompt(`Cost per share for ${l.symbol}`, String(l.cost));
    if (c === null) return;
    await patch(`/api/port/positions/${l.id}`, { qty: Number(q), cost: Number(c) });
    invalidate("/api/port");
    reload();
    risk.reload();
  };

  const cols: Col<Lot>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (l) => <span className="label">{l.symbol}</span> },
    { key: "qty", label: "Qty", kind: "num", width: 80 },
    { key: "cost", label: "Cost/sh", kind: "price", width: 84 },
    { key: "last", label: "Last", kind: "price", width: 84, render: (l) => (l.last == null ? <span className="na" data-tip={`N/A — ${l.quote_error || "no quote"}`}>N/A</span> : <span data-tip={metaTip(l.meta)}>{fmt(l.last)}</span>) },
    { key: "change_pct", label: "Day %", kind: "pct", width: 70, color: true },
    { key: "market_value", label: "Mkt Value", kind: "num", width: 104 },
    { key: "cost_basis", label: "Cost Basis", kind: "num", width: 104 },
    { key: "pnl", label: "Unreal P&L", kind: "chg", width: 104, color: true },
    { key: "pnl_pct", label: "P&L %", kind: "pct", width: 76, color: true },
    { key: "day_pnl", label: "Day P&L", kind: "chg", width: 94, color: true },
    { key: "sector", label: "Sector", kind: "text", width: 150 },
    { key: "opened", label: "Opened", kind: "text", width: 90 },
  ];
  const r = risk.data;
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        {Array.from(new Set([...data.portfolios, pf])).map((p) => (
          <button key={p} className={`btn sm ${p === pf ? "on" : ""}`} onClick={() => setPf(p)}>{p}</button>
        ))}
        <button className="btn sm" onClick={() => { const n = prompt("New portfolio name"); if (n) setPf(n.trim().slice(0, 40)); }}>+</button>
        <span className="muted">|</span>
        <input className="inp" style={{ width: 70 }} placeholder="TICKER" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase() })} />
        <input className="inp" style={{ width: 64 }} placeholder="qty" value={form.qty} onChange={(e) => setForm({ ...form, qty: e.target.value })} />
        <input className="inp" style={{ width: 70 }} placeholder="cost/sh" value={form.cost} onChange={(e) => setForm({ ...form, cost: e.target.value })} />
        <input className="inp" style={{ width: 104 }} type="date" value={form.opened} onChange={(e) => setForm({ ...form, opened: e.target.value })} />
        <button className="btn" onClick={add}>ADD</button>
        {msg && <span className="down">{msg}</span>}
      </div>
      <div className="pad" style={{ display: "flex", gap: 20, flexWrap: "wrap", borderBottom: "1px solid var(--line)" }}>
        <div>
          <div className="muted">MARKET VALUE</div>
          <div className="label" style={{ fontSize: 16, fontWeight: 700 }}>{fmt(totals.mv)}</div>
        </div>
        <div>
          <div className="muted">UNREALISED P&L</div>
          <div className={cls(totals.pnl)} style={{ fontSize: 16 }}>{fmtChg(totals.pnl)} ({fmtPct(totals.pnlPct)})</div>
        </div>
        <div>
          <div className="muted">DAY P&L</div>
          <div className={cls(totals.day)} style={{ fontSize: 16 }}>{fmtChg(totals.day)} ({fmtPct(totals.dayPct)})</div>
        </div>
        {r ? (
          <div data-tip={`${r.method}\nPeriod ${r.start} → ${r.end} (${r.observations} daily returns)\nRisk-free: ${r.risk_free_source}${Object.keys(r.excluded).length ? `\nExcluded (no history): ${Object.entries(r.excluded).map(([k, v]) => `${k}: ${v}`).join("; ")}` : ""}`}>
            <div className="muted">RISK vs SPY ({period}) ⓘ</div>
            <div className="label">
              β {fmt(r.beta)} · Sharpe {fmt(r.sharpe)} · Vol {fmt(r.ann_vol_pct, 1)}% · Ret {fmtPct(r.ann_return_pct, 1)}
            </div>
            <div className="muted">
              Max DD <span className="down">{fmt(r.drawdown.max_drawdown_pct, 1)}%</span> ({r.drawdown.peak}→{r.drawdown.trough}) vs SPY <span className="down">{fmt(r.bench_drawdown.max_drawdown_pct, 1)}%</span>
            </div>
          </div>
        ) : risk.error ? (
          <div className="na" data-tip={risk.error.message}>Risk N/A — {risk.error.message}</div>
        ) : hasLots ? (
          <div className="muted">computing risk…</div>
        ) : null}
        <span style={{ display: "flex", gap: 3, alignItems: "flex-start" }}>
          {["3M", "6M", "1Y", "3Y", "5Y"].map((p) => <button key={p} className={`btn sm ${period === p ? "on" : ""}`} onClick={() => setPeriod(p)}>{p}</button>)}
        </span>
      </div>
      {hasLots ? (
        <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
          <div style={{ flex: 3, minWidth: 0 }}>
            <DataTable
              rows={lots}
              cols={cols}
              rowKey={(l) => String(l.id)}
              filename={`portfolio-${pf}`}
              onSelect={(l) => l && setTicker(panel, l.symbol)}
              onActivate={editLot}
              onKey={(e, l) => { if ((e.key === "Delete" || e.key === "Backspace") && l && confirm(`Remove ${l.symbol} lot?`)) removeLot(l.id); }}
              footer={<span className="muted">Enter: edit lot · Del: remove lot</span>}
            />
          </div>
          <div style={{ flex: 2, minWidth: 220, borderLeft: "1px solid var(--line)", display: "flex", flexDirection: "column" }}>
            <div className="pad" style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <div>
                <div className="muted">ALLOCATION</div>
                <Pie items={data.holdings.filter((h) => h.market_value > 0).map((h) => ({ label: h.symbol, value: h.market_value }))} />
              </div>
              <div style={{ flex: 1, minWidth: 140 }}>
                <div className="muted">SECTOR EXPOSURE</div>
                {data.sectors.map((s, i) => (
                  <div key={s.sector} style={{ display: "flex", gap: 6, alignItems: "center" }} data-tip={`${s.sector}: ${fmtBig(s.value)} (sector from Yahoo quote summary)`}>
                    <span style={{ width: 8, height: 8, background: PIE[i % PIE.length], display: "inline-block" }} />
                    <span className="label" style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.sector}</span>
                    <span>{fmt(s.weight, 1)}%</span>
                  </div>
                ))}
              </div>
            </div>
            <div className="muted" style={{ padding: "0 8px" }}>GROWTH OF 100: PORTFOLIO (amber) vs SPY (grey)</div>
            <div ref={chartEl} style={{ flex: 1, minHeight: 120, position: "relative" }} />
          </div>
        </div>
      ) : (
        <div className="empty">No positions yet — add one above (ticker, quantity, cost per share).</div>
      )}
    </div>
  );
}
