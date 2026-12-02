import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, LineSeries, createChart, type Time } from "lightweight-charts";
import { chartColors } from "../core/chartTheme";
import { del, invalidate, patch, post } from "../core/api";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtBig, fmtChg, fmtPct, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Lot {
  id: number; symbol: string; qty: number; cost: number; opened: string | null; last: number | null; change: number | null; change_pct: number | null;
  meta: Meta | null; quote_error: string | null; market_value: number | null; cost_basis: number; pnl: number | null; pnl_pct: number | null;
  day_pnl: number | null; sector: string | null;
}
interface Resp {
  portfolio: string; portfolios: string[]; lots: Lot[];
  holdings: { symbol: string; market_value: number; weight: number | null; sector: string | null }[];
  sectors: { sector: string; value: number; weight: number | null }[];
}
interface Risk {
  beta: number | null; correlation: number | null; sharpe: number | null; ann_return_pct: number; ann_vol_pct: number; risk_free_source: string;
  drawdown: { max_drawdown_pct: number; peak: string; trough: string }; bench_drawdown: { max_drawdown_pct: number; peak: string; trough: string };
  start: string; end: string; observations: number; excluded: Record<string, string>; curve: { date: string; portfolio: number; benchmark: number }[]; method: string;
}
interface Tx { id: number; date: string; type: string; symbol: string | null; qty: number | null; price: number | null; amount: number | null; fees: number; note: string | null; source: string | null; lots: { lot_id: number; qty: number }[] | null }
interface BLot { lot_id: number; symbol: string; date: string; qty: number; cps: number; date_unknown: boolean; last: number | null; market_value: number | null; unrealized: number | null; term: string; days_held: number | null; long_term_on: string | null; quote_meta: Meta | null }
interface Realized { date: string; symbol: string; qty: number; proceeds: number; cost: number; gain: number; acquired: string; term: string; tx: number }
interface Book {
  portfolio: string; portfolios: string[]; transactions: Tx[]; lots: BLot[]; realized: Realized[]; income: { date: string; symbol: string; amount: number; kind: string }[];
  errors: { tx: number; date: string; error: string }[]; cash: number | null; cash_tracked: boolean; market_value: number | null; unpriced: string[];
  totals: { unrealized: Record<string, number>; realized: Record<string, number>; realized_ytd: number; income_total: number; income_ytd: number; fees_total: number };
  notes: string[];
}

const TABS = ["HOLDINGS", "LOTS", "TRANSACTIONS", "INCOME & REALIZED", "SUGGESTIONS", "PERFORMANCE", "IMPORT"] as const;
const TX_TYPES = ["buy", "sell", "dividend", "reinvest", "split", "deposit", "withdrawal", "fee"];
const PIE = ["#ffa62b", "#3fd0e0", "#e05ce0", "#22d36b", "#4c8dff", "#f2e94e", "#ff8c69", "#9b8cff", "#8a949e", "#5fd3a1", "#d4a5ff", "#ff5c8a"];
const money = (v: number | null | undefined) => (v == null ? "N/A" : fmt(v));

function Pie({ items }: { items: { label: string; value: number }[] }) {
  const total = items.reduce((a, b) => a + b.value, 0);
  let acc = 0;
  const R = 48;
  if (!total) return null;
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

function LineChart({ series, height = 220 }: { series: { title: string; color: string; data: [string, number][] }[]; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      autoSize: true, height,
      layout: { background: { type: ColorType.Solid, color: chartColors().bg }, textColor: chartColors().text, fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 10 },
      grid: { vertLines: { color: chartColors().grid }, horzLines: { color: chartColors().grid } }, rightPriceScale: { borderColor: chartColors().border }, timeScale: { borderColor: chartColors().border },
    });
    for (const s of series) c.addSeries(LineSeries, { color: s.color, lineWidth: s.color === "#ffa62b" ? 2 : 1, title: s.title }).setData(s.data.map(([d, v]) => ({ time: d as Time, value: v })));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [series]);
  return <div ref={el} style={{ height, position: "relative" }} />;
}

export default function PORT({ panel }: FnProps) {
  const [pf, setPf] = useState("Main");
  const [tab, setTab] = useState<(typeof TABS)[number]>("HOLDINGS");
  const [tick, setTick] = useState(0);
  const book = useApi<Book>(`/api/port/book?portfolio=${encodeURIComponent(pf)}&t=${tick}`, 60000);
  const refresh = () => { invalidate("/api/port"); setTick((t) => t + 1); };
  const portfolios = Array.from(new Set([...(book.data?.portfolios ?? ["Main"]), pf]));
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        {portfolios.map((p) => <button key={p} className={`btn sm ${p === pf ? "on" : ""}`} onClick={() => setPf(p)}>{p}</button>)}
        <button className="btn sm" onClick={() => { const n = prompt("New portfolio name"); if (n) setPf(n.trim().slice(0, 40)); }}>+</button>
        <span className="muted">|</span>
        {TABS.map((t) => <button key={t} className={`btn sm ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>{t}</button>)}
      </div>
      <TxForm pf={pf} book={book.data} onDone={refresh} />
      {book.data && <Summary b={book.data} />}
      <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
        {book.loading && !book.data ? <Loading what="portfolio ledger" /> : book.error && !book.data ? <ErrorBox error={book.error} what="portfolio" /> : book.data && (
          <>
            {tab === "HOLDINGS" && <Holdings pf={pf} panel={panel} tick={tick} />}
            {tab === "LOTS" && <Lots b={book.data} panel={panel} />}
            {tab === "TRANSACTIONS" && <Transactions b={book.data} onDone={refresh} />}
            {tab === "INCOME & REALIZED" && <IncomeRealized b={book.data} />}
            {tab === "SUGGESTIONS" && <Suggestions pf={pf} onDone={refresh} tick={tick} />}
            {tab === "PERFORMANCE" && <Performance pf={pf} tick={tick} />}
            {tab === "IMPORT" && <Import pf={pf} onDone={refresh} />}
          </>
        )}
      </div>
    </div>
  );
}

function Summary({ b }: { b: Book }) {
  const u = b.totals.unrealized, r = b.totals.realized;
  const ut = u.short + u.long + u.unknown;
  return (
    <div className="pad" style={{ display: "flex", gap: 18, flexWrap: "wrap", borderBottom: "1px solid var(--line)" }}>
      <span><span className="muted">MARKET VALUE </span><b className="label">{b.market_value == null ? <span className="na" data-tip={`no quote for ${b.unpriced.join(", ")}`}>N/A</span> : fmt(b.market_value)}</b></span>
      <span data-tip={b.cash_tracked ? "from your deposits, withdrawals, trades, dividends and fees" : "Record deposits/withdrawals to track cash"}><span className="muted">CASH </span><b>{b.cash_tracked ? money(b.cash) : "not tracked"}</b></span>
      <span data-tip={`short-term ${fmtChg(u.short)} · long-term ${fmtChg(u.long)}${u.unknown ? ` · unknown term ${fmtChg(u.unknown)}` : ""} (computed: (last − cost/share) × shares)`}>
        <span className="muted">UNREALIZED </span><b className={cls(ut)}>{fmtChg(ut)}</b>
      </span>
      <span data-tip={`short-term ${fmtChg(r.short)} · long-term ${fmtChg(r.long)}${r.unknown ? ` · unknown ${fmtChg(r.unknown)}` : ""}`}><span className="muted">REALIZED (YTD) </span><b className={cls(b.totals.realized_ytd)}>{fmtChg(b.totals.realized_ytd)}</b></span>
      <span><span className="muted">INCOME (YTD) </span><b className="up">{fmt(b.totals.income_ytd)}</b></span>
      <span className="muted" data-tip={b.notes.join("\n")}>ⓘ</span>
      {b.errors.map((e) => <span key={e.tx} className="warn">⚠ {e.date}: {e.error}</span>)}
    </div>
  );
}

function TxForm({ pf, book, onDone }: { pf: string; book?: Book; onDone: () => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const [f, setF] = useState({ type: "buy", date: today, symbol: "", qty: "", price: "", amount: "", fees: "", note: "" });
  const [lotSel, setLotSel] = useState<Record<number, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const t = f.type;
  const showQty = ["buy", "sell", "reinvest", "split"].includes(t), showPrice = ["buy", "sell", "reinvest"].includes(t);
  const showAmt = ["dividend", "reinvest", "deposit", "withdrawal", "fee"].includes(t), showSym = !["deposit", "withdrawal"].includes(t);
  const lots = t === "sell" && f.symbol ? (book?.lots ?? []).filter((l) => l.symbol === f.symbol.toUpperCase()) : [];
  const submit = async () => {
    const chosen = Object.entries(lotSel).filter(([, q]) => Number(q) > 0).map(([id, q]) => ({ lot_id: Number(id), qty: Number(q) }));
    try {
      const r = await post<{ id: number; warning: string | null }>("/api/port/ledger", { portfolio: pf, type: t, date: f.date, symbol: f.symbol || null, qty: f.qty ? Number(f.qty) : null, price: f.price ? Number(f.price) : null,
        amount: f.amount ? Number(f.amount) : null, fees: f.fees ? Number(f.fees) : 0, note: f.note || null, lots: chosen.length ? chosen : null });
      setF({ ...f, symbol: t === "deposit" || t === "withdrawal" ? "" : f.symbol, qty: "", price: "", amount: "", fees: "", note: "" });
      setLotSel({});
      setMsg(r.warning ?? "recorded");
      onDone();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  return (
    <div className="toolbar" style={{ position: "static" }}>
      <span className="label">ADD</span>
      <select className="inp" value={t} onChange={(e) => setF({ ...f, type: e.target.value })}>{TX_TYPES.map((x) => <option key={x}>{x}</option>)}</select>
      <input className="inp" type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
      {showSym && <input className="inp" style={{ width: 70 }} placeholder="TICKER" value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value.toUpperCase() })} />}
      {showQty && <input className="inp" style={{ width: 70 }} placeholder={t === "split" ? "ratio (4 = 4:1)" : "shares"} value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} />}
      {showPrice && <input className="inp" style={{ width: 70 }} placeholder="price" value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} />}
      {showAmt && <input className="inp" style={{ width: 80 }} placeholder="amount $" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} />}
      {["buy", "sell", "reinvest"].includes(t) && <input className="inp" style={{ width: 56 }} placeholder="fees" value={f.fees} onChange={(e) => setF({ ...f, fees: e.target.value })} />}
      <input className="inp" style={{ width: 120 }} placeholder="note" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
      <button className="btn sm on" onClick={submit}>RECORD</button>
      {msg && <span className={msg === "recorded" ? "up" : "down"}>{msg}</span>}
      {lots.length > 0 && (
        <span style={{ display: "inline-flex", gap: 6, flexWrap: "wrap", alignItems: "center" }} data-tip="Leave empty for FIFO (oldest first), or enter shares per lot (must add up to the sell quantity)">
          <span className="muted">lots (blank = FIFO):</span>
          {lots.map((l) => (
            <label key={l.lot_id}><span className="muted">{l.date} {fmt(l.qty, 0)}@{fmt(l.cps)} {l.term === "long" ? "LT" : l.term === "short" ? "ST" : "?"}</span>
              <input className="inp" style={{ width: 50 }} value={lotSel[l.lot_id] ?? ""} onChange={(e) => setLotSel({ ...lotSel, [l.lot_id]: e.target.value })} /></label>
          ))}
        </span>
      )}
    </div>
  );
}

function Holdings({ pf, panel, tick }: { pf: string; panel: number; tick: number }) {
  const [period, setPeriod] = useState("1Y");
  const { data, error, loading } = useApi<Resp>(`/api/port?portfolio=${encodeURIComponent(pf)}&t=${tick}`, 60000);
  const hasLots = !!data?.lots.length;
  const risk = useApi<Risk>(hasLots ? `/api/port/risk?portfolio=${encodeURIComponent(pf)}&period=${period}&t=${tick}` : null);
  const setTicker = useStore((s) => s.setTicker);
  const syms = useMemo(() => Array.from(new Set(data?.lots.map((l) => l.symbol) || [])), [data]);
  const live = useLiveQuotes(syms);
  const lots = useMemo(() => (data?.lots || []).map((l) => {
    const q = live[l.symbol];
    if (!q?.data || q.data.last == null) return l;
    const mv = l.qty * q.data.last;
    return { ...l, last: q.data.last, change: q.data.change, change_pct: q.data.change_pct, meta: q.meta ?? l.meta, market_value: mv, pnl: mv - l.cost_basis,
      pnl_pct: l.cost_basis ? ((mv - l.cost_basis) / Math.abs(l.cost_basis)) * 100 : null, day_pnl: q.data.change != null ? l.qty * q.data.change : l.day_pnl };
  }), [data, live]);
  const totals = useMemo(() => {
    const priced = lots.filter((l) => l.market_value != null);
    const day = priced.reduce((a, l) => a + (l.day_pnl || 0), 0), mv = priced.reduce((a, l) => a + (l.market_value || 0), 0);
    return { day, dayPct: mv - day ? (day / (mv - day)) * 100 : null };
  }, [lots]);
  const curve = useMemo(() => risk.data ? [
    { title: "Portfolio", color: "#ffa62b", data: risk.data.curve.map((p) => [p.date, p.portfolio] as [string, number]) },
    { title: "SPY", color: "#8a949e", data: risk.data.curve.map((p) => [p.date, p.benchmark] as [string, number]) }] : [], [risk.data]);
  if (loading && !data) return <Loading what="holdings" />;
  if (error && !data) return <ErrorBox error={error} what="holdings" />;
  if (!data) return null;
  if (!hasLots) return <div className="empty">No holdings yet — record a buy above, or import a CSV from your broker (IMPORT tab).</div>;
  const cols: Col<Lot>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (l) => <span className="label">{l.symbol}</span> },
    { key: "qty", label: "Qty", kind: "num", width: 80 },
    { key: "cost", label: "Cost/sh", kind: "price", width: 84 },
    { key: "last", label: "Last", kind: "price", width: 84, render: (l) => (l.last == null ? <span className="na" data-tip={`N/A — ${l.quote_error || "no quote"}`}>N/A</span> : <span data-tip={metaTip(l.meta)}>{fmt(l.last)}</span>) },
    { key: "change_pct", label: "Day %", kind: "pct", width: 70, color: true },
    { key: "market_value", label: "Mkt Value", kind: "num", width: 104 },
    { key: "pnl", label: "Unreal P&L", kind: "chg", width: 104, color: true },
    { key: "pnl_pct", label: "P&L %", kind: "pct", width: 76, color: true },
    { key: "day_pnl", label: "Day P&L", kind: "chg", width: 94, color: true },
    { key: "sector", label: "Sector", kind: "text", width: 150 },
    { key: "opened", label: "Acquired", kind: "text", width: 90, render: (l) => (l.opened ? <span>{l.opened}</span> : <span className="na" data-tip="purchase date unknown">?</span>) },
  ];
  const r = risk.data;
  return (
    <div style={{ display: "flex", height: "100%", minHeight: 0 }}>
      <div style={{ flex: 3, minWidth: 0, display: "flex", flexDirection: "column" }}>
        <div className="pad" style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>
          <span><span className="muted">DAY P&L </span><b className={cls(totals.day)}>{fmtChg(totals.day)} ({fmtPct(totals.dayPct)})</b></span>
          {r ? (
            <span data-tip={`${r.method}\nPeriod ${r.start} → ${r.end} (${r.observations} daily returns)\nRisk-free: ${r.risk_free_source}`}>
              <span className="muted">RISK vs SPY ({period}) ⓘ </span>β {fmt(r.beta)} · Sharpe {fmt(r.sharpe)} · Vol {fmt(r.ann_vol_pct, 1)}% · Max DD <span className="down">{fmt(r.drawdown.max_drawdown_pct, 1)}%</span>
            </span>
          ) : risk.error ? <span className="na">Risk N/A — {risk.error.message}</span> : <span className="muted">computing risk…</span>}
          {["3M", "6M", "1Y", "3Y", "5Y"].map((p) => <button key={p} className={`btn sm ${period === p ? "on" : ""}`} onClick={() => setPeriod(p)}>{p}</button>)}
        </div>
        <div style={{ flex: 1, minHeight: 200 }}>
          <DataTable rows={lots} cols={cols} rowKey={(l) => String(l.id)} filename={`portfolio-${pf}`} onSelect={(l) => l && setTicker(panel, l.symbol)}
            footer={<span className="muted">Positions are derived from the TRANSACTIONS ledger · one row per lot</span>} />
        </div>
      </div>
      <div style={{ flex: 2, minWidth: 220, borderLeft: "1px solid var(--line)" }} className="pad">
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <div><div className="muted">ALLOCATION</div><Pie items={data.holdings.filter((h) => h.market_value > 0).map((h) => ({ label: h.symbol, value: h.market_value }))} /></div>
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
        <div className="muted">GROWTH OF 100 (current holdings, hypothetical) vs SPY</div>
        {curve.length > 0 && <LineChart series={curve} height={200} />}
      </div>
    </div>
  );
}

function Lots({ b, panel }: { b: Book; panel: number }) {
  const setTicker = useStore((s) => s.setTicker);
  const cols: Col<BLot>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (l) => <span className="label">{l.symbol}</span> },
    { key: "date", label: "Acquired", kind: "text", width: 92, render: (l) => (l.date_unknown ? <span className="na" data-tip="purchase date unknown (migrated position)">unknown</span> : <span>{l.date}</span>) },
    { key: "lot_id", label: "Lot", kind: "int", width: 50 },
    { key: "qty", label: "Shares", kind: "num", width: 80 },
    { key: "cps", label: "Cost/sh", kind: "price", width: 84, tip: () => "includes buy fees" },
    { key: "last", label: "Last", kind: "price", width: 80, tip: (l) => metaTip(l.quote_meta) },
    { key: "market_value", label: "Value", kind: "num", width: 100 },
    { key: "unrealized", label: "Unreal P&L", kind: "chg", width: 100, color: true },
    { key: "term", label: "Term", kind: "text", width: 70, render: (l) => <span className={l.term === "long" ? "up" : l.term === "short" ? "label" : "na"}>{l.term.toUpperCase()}</span> },
    { key: "days_held", label: "Days", kind: "int", width: 60 },
    { key: "long_term_on", label: "Long-term from", kind: "text", width: 100 },
  ];
  return <DataTable rows={b.lots} cols={cols} rowKey={(l) => `${l.lot_id}`} filename={`lots-${b.portfolio}`} onSelect={(l) => l && setTicker(panel, l.symbol)}
    emptyText="No open lots" footer={<span className="muted">Long-term = held more than 365 days (not tax advice)</span>} />;
}

function Transactions({ b, onDone }: { b: Book; onDone: () => void }) {
  const cols: Col<Tx>[] = [
    { key: "date", label: "Date", kind: "text", width: 92 },
    { key: "type", label: "Type", kind: "text", width: 80, render: (t) => <span className={t.type === "buy" || t.type === "deposit" ? "up" : t.type === "sell" || t.type === "withdrawal" ? "down" : "label"}>{t.type.toUpperCase()}</span> },
    { key: "symbol", label: "Ticker", kind: "text", width: 70 },
    { key: "qty", label: "Qty / ratio", kind: "num", width: 90 },
    { key: "price", label: "Price", kind: "price", width: 80 },
    { key: "amount", label: "Amount", kind: "num", width: 90 },
    { key: "fees", label: "Fees", kind: "num", width: 60 },
    { key: "lots", label: "Lots", kind: "text", width: 90, get: (t) => (t.lots ? t.lots.map((l) => `#${l.lot_id}×${l.qty}`).join(" ") : t.type === "sell" ? "FIFO" : "") },
    { key: "note", label: "Note", kind: "text", width: 260 },
    { key: "source", label: "Source", kind: "text", width: 80 },
  ];
  const edit = async (t: Tx) => {
    const d = prompt(`Date for this ${t.type} (YYYY-MM-DD)`, t.date);
    if (d === null) return;
    const ch: Record<string, unknown> = { date: d.trim() };
    if (t.price != null) {
      const p = prompt("Price per share", String(t.price));
      if (p === null) return;
      ch.price = Number(p);
    }
    if (t.amount != null) {
      const a = prompt("Amount ($)", String(t.amount));
      if (a === null) return;
      ch.amount = Number(a);
    }
    try {
      await patch(`/api/port/ledger/${t.id}`, ch);
      onDone();
    } catch (e: any) {
      alert(e.message);
    }
  };
  return <DataTable rows={[...b.transactions].reverse()} cols={cols} rowKey={(t) => String(t.id)} filename={`ledger-${b.portfolio}`}
    onActivate={edit}
    onKey={async (e, t) => { if ((e.key === "Delete" || e.key === "Backspace") && t && confirm(`Delete ${t.type} ${t.symbol ?? ""} on ${t.date}?`)) { await del(`/api/port/ledger/${t.id}`); onDone(); } }}
    emptyText="No transactions yet" footer={<span className="muted">Enter: edit date / price / amount · Del: delete · lots and P&L are recomputed from the ledger</span>} />;
}

function IncomeRealized({ b }: { b: Book }) {
  return (
    <div className="pad" style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
      <div style={{ flex: 1, minWidth: 360 }}>
        <div className="section-h">REALIZED GAINS</div>
        <table className="legs-table" style={{ width: "100%" }}>
          <thead><tr><th>Sold</th><th>Ticker</th><th className="num">Shares</th><th>Acquired</th><th className="num">Proceeds</th><th className="num">Cost</th><th className="num">Gain</th><th>Term</th></tr></thead>
          <tbody>{[...b.realized].reverse().map((r, i) => (
            <tr key={i}><td>{r.date}</td><td className="label">{r.symbol}</td><td className="num">{fmt(r.qty, 0)}</td><td>{r.acquired}</td><td className="num">{fmt(r.proceeds)}</td><td className="num">{fmt(r.cost)}</td>
              <td className={`num ${cls(r.gain)}`}>{fmtChg(r.gain)}</td><td>{r.term.toUpperCase()}</td></tr>))}</tbody>
        </table>
        {!b.realized.length && <div className="empty">No sales yet</div>}
      </div>
      <div style={{ flex: 1, minWidth: 300 }}>
        <div className="section-h">INCOME (DIVIDENDS)</div>
        <table className="legs-table" style={{ width: "100%" }}>
          <thead><tr><th>Date</th><th>Ticker</th><th>Kind</th><th className="num">Amount</th></tr></thead>
          <tbody>{[...b.income].reverse().map((r, i) => <tr key={i}><td>{r.date}</td><td className="label">{r.symbol}</td><td>{r.kind}</td><td className="num up">{fmt(r.amount)}</td></tr>)}</tbody>
        </table>
        {!b.income.length && <div className="empty">No dividends recorded — see SUGGESTIONS</div>}
      </div>
    </div>
  );
}

function Suggestions({ pf, onDone, tick }: { pf: string; onDone: () => void; tick: number }) {
  const s = useApi<{ suggestions: any[] }>(`/api/port/suggestions?portfolio=${encodeURIComponent(pf)}&t=${tick}`);
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (path: string, body: any) => {
    try { await post(path, { portfolio: pf, ...body }); setMsg(null); onDone(); } catch (e: any) { setMsg(e.message); }
  };
  if (s.loading && !s.data) return <Loading what="dividend & split history" />;
  if (s.error && !s.data) return <ErrorBox error={s.error} what="suggestions" />;
  const rows = s.data?.suggestions ?? [];
  return (
    <div className="pad">
      <div className="muted">Dividends and splits from real history (Yahoo; FMP pay dates when available) while you held the shares, not yet in your ledger. Nothing is added until you confirm.</div>
      {msg && <div className="err">{msg}</div>}
      {!rows.length && <div className="empty">Nothing pending.</div>}
      <table className="legs-table" style={{ marginTop: 4 }}>
        <tbody>
          {rows.map((x) => (
            <tr key={x.key}>
              <td className="label">{x.symbol}</td>
              {x.kind === "dividend" ? (
                <>
                  <td>DIVIDEND</td><td>ex {x.ex_date}{x.pay_date ? ` · paid ${x.pay_date}` : ""}</td>
                  <td className="num">${fmt(x.per_share, 4)} × {fmt(x.shares, 0)} sh = <b>${fmt(x.amount)}</b></td>
                  <td className="muted" data-tip={x.note ?? ""}>{x.source}{x.note ? " ⓘ" : ""}</td>
                  <td><button className="btn sm" onClick={() => act("/api/port/suggestions/accept", { key: x.key, mode: "cash" })}>ADD AS CASH</button>
                    <button className="btn sm" onClick={() => act("/api/port/suggestions/accept", { key: x.key, mode: "reinvest" })} data-tip="Reinvested at that day's real closing price">REINVESTED</button></td>
                </>
              ) : (
                <>
                  <td>SPLIT</td><td>{x.date}</td><td className="num">{fmt(x.ratio, 4)}-for-1 · {fmt(x.shares, 0)} → {fmt(x.shares_after, 0)} sh</td><td className="muted">{x.source}</td>
                  <td><button className="btn sm" onClick={() => act("/api/port/suggestions/accept", { key: x.key })}>ADD SPLIT</button></td>
                </>
              )}
              <td><button className="btn sm" onClick={() => act("/api/port/suggestions/dismiss", { key: x.key })}>DISMISS</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Performance({ pf, tick }: { pf: string; tick: number }) {
  const [bench, setBench] = useState("SPY");
  const [input, setInput] = useState("SPY");
  const p = useApi<any>(`/api/port/performance?portfolio=${encodeURIComponent(pf)}&benchmark=${bench}&t=${tick}`);
  const series = useMemo(() => p.data ? [
    { title: `${pf} (TWR)`, color: "#ffa62b", data: p.data.series as [string, number][] },
    { title: `${bench} (total return)`, color: "#8a949e", data: p.data.benchmark_series as [string, number][] }] : [], [p.data]);
  return (
    <div className="pad">
      <div className="toolbar" style={{ position: "static", padding: 0 }}>
        <span className="muted">benchmark</span>
        <input className="inp" style={{ width: 70 }} value={input} onChange={(e) => setInput(e.target.value.toUpperCase())} onKeyDown={(e) => e.key === "Enter" && setBench(input)} />
        <button className="btn sm" onClick={() => setBench(input)}>APPLY</button>
      </div>
      {p.loading && !p.data && <Loading what="performance (downloads daily history the first time)" />}
      {p.error && !p.data && <ErrorBox error={p.error} what="performance" />}
      {p.data && (
        <>
          <div style={{ display: "flex", gap: 20, flexWrap: "wrap", margin: "6px 0" }} data-tip={p.data.notes.join("\n\n")}>
            <span><span className="muted">PERIOD </span>{p.data.start} → {p.data.end}</span>
            <span><span className="muted">TIME-WEIGHTED </span><b className={cls(p.data.twr_pct)}>{fmtPct(p.data.twr_pct)}</b>{p.data.twr_ann_pct != null && <span className="muted"> ({fmtPct(p.data.twr_ann_pct)}/yr)</span>}</span>
            <span><span className="muted">{bench} </span><b className={cls(p.data.benchmark_pct)}>{fmtPct(p.data.benchmark_pct)}</b>{p.data.benchmark_ann_pct != null && <span className="muted"> ({fmtPct(p.data.benchmark_ann_pct)}/yr)</span>}</span>
            <span><span className="muted">MONEY-WEIGHTED (IRR) </span><b className={cls(p.data.irr_pct)}>{p.data.irr_pct == null ? "N/A" : `${fmtPct(p.data.irr_pct)}/yr`}</b></span>
            <span className="muted">ⓘ computed</span>
          </div>
          {p.data.unpriced.length > 0 && <div className="warn">No price history for: {p.data.unpriced.join(", ")} — days without a price are skipped, not filled.</div>}
          <LineChart series={series} height={280} />
        </>
      )}
    </div>
  );
}

function Import({ pf, onDone }: { pf: string; onDone: () => void }) {
  const presets = useApi<{ presets: Record<string, any> }>("/api/port/import/presets");
  const [text, setText] = useState("");
  const [preset, setPreset] = useState("schwab");
  const [custom, setCustom] = useState(false);
  const [map, setMap] = useState<Record<string, string>>({ date: "", action: "", symbol: "", qty: "", price: "", amount: "", fees: "" });
  const [res, setRes] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const body = () => ({ portfolio: pf, text, preset: custom ? null : preset,
    mapping: custom ? { ...map, fees: map.fees ? map.fees.split(",").map((x) => x.trim()).filter(Boolean) : [] } : null });
  const run = async (commit: boolean) => {
    try {
      const r = await post<any>(`/api/port/import/${commit ? "commit" : "preview"}`, body());
      setRes(r);
      setMsg(commit ? `Imported ${r.committed} new transactions (duplicates skipped).` : null);
      if (commit) onDone();
    } catch (e: any) { setMsg(e.message); }
  };
  return (
    <div className="pad">
      <div className="toolbar" style={{ position: "static", padding: 0 }}>
        <span className="label">CSV IMPORT</span>
        <input type="file" accept=".csv,text/csv" onChange={async (e) => { const f = e.target.files?.[0]; if (f) setText(await f.text()); }} />
        <label><input type="checkbox" checked={!custom} onChange={(e) => setCustom(!e.target.checked)} /> broker preset</label>
        {!custom ? (
          <select className="inp" value={preset} onChange={(e) => setPreset(e.target.value)}>
            {Object.entries(presets.data?.presets ?? {}).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}
          </select>
        ) : (
          (["date", "action", "symbol", "qty", "price", "amount", "fees"] as const).map((k) => (
            <label key={k}><span className="muted">{k}</span>
              {res?.headers?.length ? (
                <select className="inp" value={map[k]} onChange={(e) => setMap({ ...map, [k]: e.target.value })}>
                  <option value="">—</option>{res.headers.map((h: string) => <option key={h}>{h}</option>)}
                </select>
              ) : <input className="inp" style={{ width: 90 }} placeholder="column" value={map[k]} onChange={(e) => setMap({ ...map, [k]: e.target.value })} />}
            </label>
          ))
        )}
        <button className="btn sm" disabled={!text} onClick={() => run(false)}>PREVIEW</button>
        {res && !res.error && res.rows.length > 0 && <button className="btn sm on" onClick={() => run(true)}>IMPORT {res.rows.filter((r: any) => !r.duplicate).length} ROWS</button>}
      </div>
      <div className="muted">Presets match the column names in Fidelity, Schwab, Vanguard and Robinhood exports. If yours differ, untick "broker preset", press PREVIEW to load the headers, and map the columns. The action column decides the type (buy/sell/dividend/reinvest/deposit/withdrawal/fee).</div>
      {!text && <textarea className="inp" style={{ width: "100%", height: 80, marginTop: 4 }} placeholder="…or paste CSV text here" onChange={(e) => setText(e.target.value)} />}
      {msg && <div className={msg.startsWith("Imported") ? "up" : "err"}>{msg}</div>}
      {res?.error && <div className="err">{res.error}{res.headers?.length ? ` — columns found: ${res.headers.join(", ")}` : ""}</div>}
      {res && !res.error && (
        <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 6 }}>
          <div style={{ flex: 1, minWidth: 360 }}>
            <div className="section-h">WILL IMPORT ({res.rows.length})</div>
            <table className="legs-table"><tbody>
              {res.rows.slice(0, 300).map((r: any) => (
                <tr key={r.line} className={r.duplicate ? "muted" : ""}><td>{r.line}</td><td>{r.date}</td><td className="label">{r.type.toUpperCase()}</td><td>{r.symbol}</td>
                  <td className="num">{r.qty ?? ""}</td><td className="num">{r.price ?? ""}</td><td className="num">{r.amount ?? ""}</td><td>{r.duplicate ? "already imported" : ""}</td></tr>))}
            </tbody></table>
          </div>
          <div style={{ flex: 1, minWidth: 300 }}>
            <div className="section-h">COULD NOT PARSE ({res.unparsed.length})</div>
            <table className="legs-table"><tbody>
              {res.unparsed.slice(0, 300).map((r: any) => <tr key={r.line}><td>{r.line}</td><td className="down">{r.reason}</td><td className="muted">{Object.values(r.raw).slice(0, 4).join(" · ")}</td></tr>)}
            </tbody></table>
          </div>
        </div>
      )}
    </div>
  );
}
