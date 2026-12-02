import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, LineSeries, createChart, type Time } from "lightweight-charts";
import { chartColors } from "../core/chartTheme";
import { del, invalidate, patch, post } from "../core/api";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtChg, fmtPct, fmtTime } from "../core/format";
import { useStore } from "../core/store";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { rememberAccount, rememberedAccount, useAccounts } from "./TICKET";
import type { FnProps } from ".";

interface Pos {
  symbol: string;
  qty: number;
  avg_cost: number;
  last: number | null;
  quote_time: string | null;
  quote_source: string | null;
  freshness: string | null;
  market_value: number | null;
  unrealized: number | null;
  day_pnl: number | null;
  pct_of_account?: number | null;
}
interface Ord {
  id: number;
  symbol: string;
  side: string;
  qty: number;
  order_type: string;
  limit_price: number | null;
  stop_price: number | null;
  trail_amount: number | null;
  trail_percent: number | null;
  tif: string;
  status: string;
  reason: string | null;
  role: string | null;
  created: number;
  filled_at: number | null;
  fill_price: number | null;
  extended: number;
}
interface View {
  account: { id: number; name: string; account_type: string; starting_cash: number; cash: number };
  settings: Record<string, number | boolean>;
  cash: number;
  long_value: number;
  short_value: number;
  equity: number | null;
  equity_reason: string | null;
  buying_power: number | null;
  initial_requirement: number | null;
  maintenance_requirement: number | null;
  margin_call: boolean | null;
  day_pnl: number | null;
  day_pnl_basis: string;
  total_pnl: number | null;
  positions: Pos[];
  working: Ord[];
  session: string;
  rules: string;
  option_positions: OptPos[];
  option_long_value: number;
  option_short_value: number;
  option_requirement: number;
  option_requirement_detail: Record<string, { requirement: number | null; detail: string }>;
  option_errors: string[];
  combos_working: Combo[];
  option_rules: string;
}
interface OptPos {
  contract: string; underlying: string; kind: string; strike: number; expiry: string; qty: number; avg_cost: number;
  mark: number | null; mark_basis: string; market_value: number | null; unrealized: number | null;
  quote: { bid: number | null; ask: number | null; last: number | null; fetched: string; source: string; delay: string } | null;
}
interface Combo {
  id: number; underlying: string; legs: { kind: string; side: string; ratio: number; contract: string; strike: number | null; expiry: string | null }[];
  quantity: number; order_type: string; limit_net: number | null; tif: string; status: string; reason: string | null; strategy: string | null;
  created: number; filled_at: number | null; fill_net: number | null;
}

const TABS = ["POSITIONS", "OPTIONS", "ORDERS", "HISTORY", "FILLS", "ACTIVITY", "JOURNAL", "PERFORMANCE", "SETTINGS"] as const;
const sideLabel = (s: string) => s.replace(/_/g, " ").toUpperCase();
const ts = (t: number | null) => (t ? fmtTime(new Date(t * 1000).toISOString(), true) : "—");
const orderDesc = (o: Ord) =>
  [o.order_type.replace("_", " "), o.limit_price ? `lim ${o.limit_price}` : "", o.stop_price ? `stop ${o.stop_price}` : "", o.trail_percent ? `trail ${o.trail_percent}%` : "", o.trail_amount ? `trail $${o.trail_amount}` : "", o.extended ? "EXT" : ""]
    .filter(Boolean)
    .join(" ");

export default function PAPER({ panel }: FnProps) {
  const accounts = useAccounts();
  const [aid, setAid] = useState<number | null>(rememberedAccount());
  const acct = accounts.data?.accounts.find((a) => a.id === aid) || accounts.data?.accounts[0];
  const [tab, setTab] = useState<(typeof TABS)[number]>("POSITIONS");
  const [tick, setTick] = useState(0);
  const run = useStore((s) => s.run);
  const setTicker = useStore((s) => s.setTicker);
  useEffect(() => {
    if (acct) rememberAccount(acct.id);
  }, [acct]);
  useEffect(() => {
    const on = () => setTick((t) => t + 1);
    window.addEventListener("atlas-paper", on);
    return () => window.removeEventListener("atlas-paper", on);
  }, []);
  const base = acct ? `/api/paper/accounts/${acct.id}` : null;
  const view = useApi<View>(base ? `${base}?t=${tick}` : null, 5000);

  if (accounts.loading && !accounts.data) return <Loading what="paper accounts" />;
  if (accounts.error && !accounts.data) return <ErrorBox error={accounts.error} what="paper accounts" />;

  const v = view.data;
  const refresh = () => {
    if (base) invalidate(base);
    setTick((t) => t + 1);
    accounts.reload();
  };

  const header = (
    <>
      <div className="toolbar">
        <span className="tag stale" data-tip={v?.rules ?? "Simulated paper trading"}>SIMULATED</span>
        {accounts.data?.accounts.map((a) => (
          <button key={a.id} className={`btn sm ${a.id === acct?.id ? "on" : ""}`} onClick={() => setAid(a.id)}>
            {a.name} <span className="muted">{a.account_type}</span>
          </button>
        ))}
        <button
          className="btn sm"
          onClick={async () => {
            const name = prompt("New paper account name");
            if (!name) return;
            const cash = Number(prompt("Starting cash ($)", "100000"));
            const type = confirm("Margin account? (OK = margin, Cancel = cash)") ? "margin" : "cash";
            try {
              const r = await post<{ id: number }>("/api/paper/accounts", { name, starting_cash: cash, account_type: type });
              setAid(r.id);
              refresh();
            } catch (e: any) {
              alert(e.message);
            }
          }}
        >
          + NEW
        </button>
        <span className="muted">|</span>
        {TABS.map((t) => (
          <button key={t} className={`btn sm ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>{t}</button>
        ))}
        <span style={{ marginLeft: "auto" }} />
        <button className="btn sm" onClick={() => run(panel, `${v?.positions[0]?.symbol ?? "AAPL"} TICKET`)}>NEW ORDER</button>
      </div>
      {v && (
        <div className="pad" style={{ display: "flex", gap: 18, flexWrap: "wrap", borderBottom: "1px solid var(--line)" }}>
          <Stat label="EQUITY" big value={v.equity == null ? <span className="na" data-tip={v.equity_reason ?? ""}>N/A</span> : fmt(v.equity)} tip={`cash + long value − short value (computed from latest quotes)${v.equity_reason ? `\nN/A: ${v.equity_reason}` : ""}`} />
          <Stat label="CASH" value={<span className={v.cash < 0 ? "down" : ""}>{fmt(v.cash)}</span>} />
          <Stat label="BUYING POWER" value={v.buying_power == null ? "N/A" : fmt(v.buying_power)} tip={v.account.account_type === "margin" ? "(equity − Reg T initial requirement) ÷ 50%" : "cash (no leverage in a cash account)"} />
          <Stat label="LONG / SHORT" value={`${fmt(v.long_value)} / ${fmt(v.short_value)}`} />
          {(v.option_positions.length > 0 || v.combos_working.length > 0) && (
            <Stat label="OPTIONS (LONG / SHORT / REQ.)" value={`${fmt(v.option_long_value)} / ${fmt(v.option_short_value)} / ${fmt(v.option_requirement)}`}
              tip={`Marked at mid of the latest option quotes (delayed ≥15 min). Requirement = worst-case settlement loss at expiration${v.account.account_type === "cash" ? " (reserved from cash)" : " (added to the margin requirement)"}.`} />
          )}
          <Stat label="DAY P&L" value={<span className={cls(v.day_pnl)}>{v.day_pnl == null ? "N/A" : fmtChg(v.day_pnl)}</span>} tip={v.day_pnl_basis} />
          <Stat label="TOTAL P&L" value={<span className={cls(v.total_pnl)}>{v.total_pnl == null ? "N/A" : `${fmtChg(v.total_pnl)} (${fmtPct((v.total_pnl / v.account.starting_cash) * 100)})`}</span>} tip={`vs starting cash ${fmt(v.account.starting_cash)}`} />
          {v.account.account_type === "margin" && (
            <Stat label="MARGIN (INIT / MAINT)" value={<span className={v.margin_call ? "down" : ""}>{fmt(v.initial_requirement)} / {fmt(v.maintenance_requirement)}{v.margin_call ? " ⚠ MARGIN CALL" : ""}</span>} tip="Reg T 50% initial (150% total for shorts); maintenance 25% long / 30% short" />
          )}
          <Stat label="SESSION" value={v.session.toUpperCase()} />
        </div>
      )}
    </>
  );

  if (!v) return (<>{header}{view.error ? <ErrorBox error={view.error} what="paper account" /> : <Loading what="account" />}</>);

  const content = (() => {
    switch (tab) {
      case "POSITIONS":
        return <Positions v={v} onSelect={(s) => setTicker(panel, s)} onTicket={(s, side) => run(panel, `${s} TICKET ${side}`)} />;
      case "OPTIONS":
        return <Options v={v} base={base!} tick={tick} refresh={refresh} onStrat={(u) => run(panel, `${u} STRAT`)} />;
      case "ORDERS":
        return <Orders rows={v.working} working refresh={refresh} />;
      case "HISTORY":
        return <OrderHistory base={base!} tick={tick} />;
      case "FILLS":
        return <Fills base={base!} tick={tick} aid={v.account.id} />;
      case "ACTIVITY":
        return <Activity base={base!} tick={tick} />;
      case "JOURNAL":
        return <Journal base={base!} tick={tick} aid={v.account.id} />;
      case "PERFORMANCE":
        return <Performance base={base!} tick={tick} />;
      case "SETTINGS":
        return <Settings v={v} refresh={refresh} onDeleted={() => { setAid(null); refresh(); }} />;
    }
  })();

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      {header}
      <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>{content}</div>
    </div>
  );
}

function Stat({ label, value, tip, big }: { label: string; value: React.ReactNode; tip?: string; big?: boolean }) {
  return (
    <div data-tip={tip}>
      <div className="muted">{label}</div>
      <div className="label" style={{ fontSize: big ? 16 : undefined, fontWeight: big ? 700 : undefined }}>{value}</div>
    </div>
  );
}

function Positions({ v, onSelect, onTicket }: { v: View; onSelect: (s: string) => void; onTicket: (s: string, side: string) => void }) {
  const cols: Col<Pos>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 80, render: (p) => <span className="label">{p.symbol}</span> },
    { key: "qty", label: "Qty", kind: "num", width: 80, color: true, render: (p) => <span className={p.qty < 0 ? "down" : ""}>{fmt(p.qty, 0)}{p.qty < 0 ? " (short)" : ""}</span> },
    { key: "avg_cost", label: "Avg cost", kind: "price", width: 90 },
    { key: "last", label: "Last", kind: "price", width: 90, tip: (p) => `${p.quote_source ?? "no quote"} · ${p.freshness ?? ""} · ${fmtTime(p.quote_time, true)}` },
    { key: "market_value", label: "Mkt value", kind: "num", width: 110 },
    { key: "unrealized", label: "Unreal P&L", kind: "chg", width: 100, color: true, tip: () => "(last − avg cost) × qty (computed)" },
    { key: "unreal_pct", label: "Unreal %", kind: "pct", width: 80, color: true, get: (p) => (p.unrealized != null ? (p.unrealized / Math.abs(p.avg_cost * p.qty)) * 100 : null) },
    { key: "day_pnl", label: "Day P&L", kind: "chg", width: 90, color: true, tip: () => "(last − previous close) × qty; positions opened today use the fill price (computed)" },
    { key: "pct_of_account", label: "% acct", kind: "num", width: 70 },
  ];
  const [sel, setSel] = useState<Pos | null>(null);
  return (
    <DataTable
      rows={v.positions}
      cols={cols}
      rowKey={(p) => p.symbol}
      filename={`paper-${v.account.name}-positions`}
      onSelect={(p) => { setSel(p); if (p) onSelect(p.symbol); }}
      onActivate={(p) => onTicket(p.symbol, p.qty > 0 ? "SELL" : "COVER")}
      emptyText="No positions — place an order with TICKET (e.g. AAPL TICKET)"
      toolbar={sel ? (
        <div className="toolbar">
          <span className="label">{sel.symbol}</span>
          <button className="btn sm" onClick={() => onTicket(sel.symbol, sel.qty > 0 ? "SELL" : "COVER")}>{sel.qty > 0 ? "SELL / CLOSE" : "COVER"}</button>
          <button className="btn sm" onClick={() => onTicket(sel.symbol, sel.qty > 0 ? "" : "SHORT")}>{sel.qty > 0 ? "BUY MORE" : "SHORT MORE"}</button>
        </div>
      ) : undefined}
      footer={<span className="muted">SIMULATED · Enter: open ticket to close</span>}
    />
  );
}

function Orders({ rows, working, refresh }: { rows: Ord[]; working?: boolean; refresh: () => void }) {
  const cols: Col<Ord>[] = [
    { key: "id", label: "#", kind: "int", width: 50 },
    { key: "created", label: "Placed", kind: "text", width: 130, render: (o) => <span className="muted">{ts(o.created)}</span> },
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (o) => <span className="label">{o.symbol}</span> },
    { key: "side", label: "Side", kind: "text", width: 110, render: (o) => <span className={o.side.startsWith("buy") ? "up" : "down"}>{sideLabel(o.side)}</span> },
    { key: "qty", label: "Qty", kind: "num", width: 60 },
    { key: "type", label: "Order", kind: "text", width: 190, get: orderDesc },
    { key: "tif", label: "TIF", kind: "text", width: 50 },
    { key: "role", label: "Role", kind: "text", width: 90 },
    { key: "status", label: "Status", kind: "text", width: 110, render: (o) => <span className={o.status === "filled" ? "up" : o.status === "rejected" ? "down" : "label"}>{o.status.replace("_", " ").toUpperCase()}</span> },
    { key: "fill_price", label: "Fill", kind: "price", width: 80 },
    { key: "reason", label: "Reason / state", kind: "text", width: 360, tip: (o) => o.reason ?? "" },
  ];
  return (
    <DataTable
      rows={rows}
      cols={cols}
      rowKey={(o) => String(o.id)}
      filename="paper-orders"
      onActivate={async (o) => {
        if (!working || !["working", "pending_parent"].includes(o.status)) return;
        const field = o.order_type === "limit" ? "limit_price" : o.order_type === "stop" ? "stop_price" : o.order_type === "stop_limit" ? "limit_price" : null;
        const qty = prompt(`Modify #${o.id}: quantity`, String(o.qty));
        if (qty === null) return;
        const changes: Record<string, number> = { qty: Number(qty) };
        if (field) {
          const px = prompt(`New ${field.replace("_", " ")}`, String((o as any)[field] ?? ""));
          if (px === null) return;
          changes[field] = Number(px);
        }
        try {
          await patch(`/api/paper/orders/${o.id}`, changes);
        } catch (e: any) {
          alert(e.message);
        }
        refresh();
      }}
      onKey={async (e, o) => {
        if (working && o && (e.key === "Delete" || e.key === "Backspace")) {
          try {
            await del(`/api/paper/orders/${o.id}`);
          } catch (err: any) {
            alert(err.message);
          }
          refresh();
        }
      }}
      emptyText={working ? "No working orders" : "No orders yet"}
      footer={<span className="muted">{working ? "SIMULATED · Enter: modify · Del: cancel" : "SIMULATED"}</span>}
    />
  );
}

function OrderHistory({ base, tick }: { base: string; tick: number }) {
  const r = useApi<{ orders: Ord[] }>(`${base}/orders?t=${tick}`, 10000);
  if (!r.data) return r.error ? <ErrorBox error={r.error} /> : <Loading />;
  return <Orders rows={r.data.orders} refresh={r.reload} />;
}

interface Fill {
  id: number;
  order_id: number;
  symbol: string;
  side: string;
  qty: number;
  price: number;
  commission: number;
  fees: number;
  realized: number | null;
  note: string | null;
  filled_at: string;
  quote: { last: number | null; last_time: string | null; last_source: string | null; bid: number | null; ask: number | null; ba_time: string | null; ba_source: string | null };
}

function quoteTip(q: Fill["quote"]) {
  return `Quote that caused this fill (SIMULATED):\nlast ${q.last ?? "N/A"} — ${q.last_source ?? "?"} @ ${fmtTime(q.last_time, true)}\nbid ${q.bid ?? "N/A"} / ask ${q.ask ?? "N/A"} — ${q.ba_source ?? "?"} @ ${fmtTime(q.ba_time, true)}`;
}

function Fills({ base, tick, aid }: { base: string; tick: number; aid: number }) {
  const r = useApi<{ fills: Fill[] }>(`${base}/fills?t=${tick}`, 10000);
  if (!r.data) return r.error ? <ErrorBox error={r.error} /> : <Loading />;
  const cols: Col<Fill>[] = [
    { key: "filled_at", label: "Time", kind: "text", width: 140, render: (f) => <span className="muted">{fmtTime(f.filled_at, true)}</span> },
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (f) => <span className="label">{f.symbol}</span> },
    { key: "side", label: "Side", kind: "text", width: 110, render: (f) => <span className={f.side.startsWith("buy") ? "up" : "down"}>{sideLabel(f.side)}</span> },
    { key: "qty", label: "Qty", kind: "num", width: 60 },
    { key: "price", label: "Price", kind: "price", width: 80, tip: (f) => quoteTip(f.quote) },
    { key: "commission", label: "Comm", kind: "price", width: 60 },
    { key: "fees", label: "Fees", kind: "price", width: 60 },
    { key: "realized", label: "Realized", kind: "chg", width: 90, color: true },
    { key: "bidask", label: "Quote bid/ask/last", kind: "text", width: 200, get: (f) => `${f.quote.bid ?? "–"} / ${f.quote.ask ?? "–"} / ${f.quote.last ?? "–"}`, tip: (f) => quoteTip(f.quote) },
    { key: "note", label: "Note", kind: "text", width: 260 },
    { key: "order_id", label: "Order #", kind: "int", width: 60 },
  ];
  return (
    <DataTable
      rows={r.data.fills}
      cols={cols}
      rowKey={(f) => String(f.id)}
      filename="paper-fills"
      onActivate={async (f) => {
        const note = prompt(`Journal note for ${sideLabel(f.side)} ${f.qty} ${f.symbol} @ ${f.price}`);
        if (note) await post(`/api/paper/accounts/${aid}/journal`, { note, fill_id: f.id, symbol: f.symbol });
      }}
      emptyText="No fills yet"
      footer={<span className="muted">SIMULATED · hover price for the quote that caused the fill · Enter: add journal note</span>}
    />
  );
}

function Activity({ base, tick }: { base: string; tick: number }) {
  const r = useApi<{ events: any[] }>(`${base}/events?t=${tick}`, 30000);
  if (!r.data) return r.error ? <ErrorBox error={r.error} /> : <Loading />;
  const cols: Col<any>[] = [
    { key: "at", label: "Time", kind: "text", width: 140, render: (e) => <span className="muted">{ts(e.at)}</span> },
    { key: "kind", label: "Type", kind: "text", width: 90, get: (e) => e.kind.toUpperCase() },
    { key: "symbol", label: "Ticker", kind: "text", width: 70 },
    { key: "amount", label: "Amount", kind: "chg", width: 100, color: true },
    { key: "status", label: "Status", kind: "text", width: 80 },
    { key: "effective", label: "Effective", kind: "text", width: 90 },
    { key: "note", label: "Details", kind: "text", width: 420, get: (e) => e.details?.note ?? "", tip: (e) => (e.details?.source ? `Source: ${e.details.source}` : "") },
  ];
  return <DataTable rows={r.data.events} cols={cols} rowKey={(e) => String(e.id)} filename="paper-activity" emptyText="No activity" footer={<span className="muted">Deposits, resets, dividends (from real dividend data), splits</span>} />;
}

function Journal({ base, tick, aid }: { base: string; tick: number; aid: number }) {
  const [t2, setT2] = useState(0);
  const r = useApi<{ journal: any[] }>(`${base}/journal?t=${tick}-${t2}`);
  const [note, setNote] = useState("");
  const [symbol, setSymbol] = useState("");
  return (
    <div className="pad">
      <div style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
        <input className="inp" style={{ width: 80 }} placeholder="TICKER" value={symbol} onChange={(e) => setSymbol(e.target.value.toUpperCase())} />
        <textarea className="inp" style={{ flex: 1, height: 54 }} placeholder="Trade idea, reasoning, lessons…" value={note} onChange={(e) => setNote(e.target.value)} />
        <button
          className="btn"
          onClick={async () => {
            if (!note.trim()) return;
            await post(`/api/paper/accounts/${aid}/journal`, { note, symbol: symbol || null });
            setNote("");
            setT2((x) => x + 1);
          }}
        >
          ADD
        </button>
      </div>
      <div className="muted" style={{ margin: "4px 0" }}>Tip: press Enter on a row in FILLS to attach a note to that trade.</div>
      {(r.data?.journal || []).map((j) => (
        <div key={j.id} style={{ borderBottom: "1px solid var(--line)", padding: "4px 0" }}>
          <span className="muted">{ts(j.at)}</span> {j.symbol && <b className="label">{j.symbol}</b>} {j.fill_id && <span className="muted">(fill #{j.fill_id})</span>}
          <button className="btn sm" style={{ float: "right" }} onClick={async () => { await del(`/api/paper/journal/${j.id}`); setT2((x) => x + 1); }}>×</button>
          <div className="desc">{j.note}</div>
        </div>
      ))}
      {r.data && !r.data.journal.length && <div className="empty">No journal entries yet</div>}
    </div>
  );
}

function Performance({ base, tick }: { base: string; tick: number }) {
  const r = useApi<{ points: any[]; summary: any; spy_error: string | null; note: string }>(`${base}/history?t=${tick}`);
  const el = useRef<HTMLDivElement>(null);
  const pts = r.data?.points || [];
  const sm = r.data?.summary;
  const stats = useMemo(() => (sm && pts.length ? { ret: sm.account_return_pct, spy: sm.spy_return_pct, from: sm.start_day, to: pts[pts.length - 1].day, spyAsOf: sm.spy_as_of } : null), [sm, pts]);
  useEffect(() => {
    if (!el.current || pts.length === 0) return;
    const c = createChart(el.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: chartColors().bg }, textColor: chartColors().text, fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 11 },
      grid: { vertLines: { color: chartColors().grid }, horzLines: { color: chartColors().grid } },
      rightPriceScale: { borderColor: chartColors().border },
      timeScale: { borderColor: chartColors().border },
    });
    c.addSeries(LineSeries, { color: "#ffa62b", lineWidth: 2, title: "Account (SIMULATED)" }).setData(pts.filter((p) => p.equity_index != null).map((p) => ({ time: p.day as Time, value: p.equity_index })));
    c.addSeries(LineSeries, { color: "#8a949e", lineWidth: 1, title: "SPY" }).setData(pts.filter((p) => p.spy_index != null).map((p) => ({ time: p.day as Time, value: p.spy_index })));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [pts]);
  if (!r.data) return r.error ? <ErrorBox error={r.error} /> : <Loading />;
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: 260 }}>
      <div className="pad">
        {stats && (
          <span>
            Since {stats.from}: account <span className={cls(stats.ret)}>{fmtPct(stats.ret)}</span> vs SPY <span className={cls(stats.spy)} data-tip={`SPY daily close as of ${stats.spyAsOf ?? "N/A"} (end-of-day data)`}>{stats.spy == null ? "N/A" : fmtPct(stats.spy)}</span>{" "}
          </span>
        )}
        <span className="muted" data-tip={r.data.note}>ⓘ base 100 · {pts.length} daily snapshot(s){r.data.spy_error ? ` · SPY N/A: ${r.data.spy_error}` : ""}</span>
        {pts.length < 2 && <div className="muted">The chart fills in as daily equity snapshots accumulate (one per day while the terminal runs).</div>}
      </div>
      <div ref={el} style={{ flex: 1, minHeight: 200, position: "relative" }} />
    </div>
  );
}

function Settings({ v, refresh, onDeleted }: { v: View; refresh: () => void; onDeleted: () => void }) {
  const s = v.settings;
  const [form, setForm] = useState<Record<string, string | boolean>>(() => Object.fromEntries(Object.entries(s).map(([k, x]) => [k, typeof x === "boolean" ? x : String(x)])));
  const [msg, setMsg] = useState<string | null>(null);
  const id = v.account.id;
  const save = async (extra?: Record<string, unknown>) => {
    try {
      const settings: Record<string, unknown> = {};
      for (const [k, x] of Object.entries(form)) settings[k] = typeof x === "boolean" ? x : Number(x);
      await patch(`/api/paper/accounts/${id}`, { settings, ...extra });
      setMsg("Saved");
      refresh();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const num = (k: string, label: string, tip?: string) => (
    <>
      <span className="k" data-tip={tip}>{label}</span>
      <span className="v"><input className="inp" style={{ width: 110, textAlign: "right" }} value={String(form[k] ?? "")} onChange={(e) => setForm({ ...form, [k]: e.target.value })} /></span>
    </>
  );
  const chk = (k: string, label: string, tip?: string) => (
    <>
      <span className="k" data-tip={tip}>{label}</span>
      <span className="v"><input type="checkbox" checked={!!form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.checked })} /></span>
    </>
  );
  return (
    <div className="pad grid-2" style={{ alignItems: "start" }}>
      <div>
        <div className="section-h">ACCOUNT</div>
        <div className="kv">
          <span className="k">Name</span>
          <span className="v label">{v.account.name}</span>
          <span className="k">Type</span>
          <span className="v">
            <button className={`btn sm ${v.account.account_type === "cash" ? "on" : ""}`} onClick={() => save({ account_type: "cash" })}>CASH</button>{" "}
            <button className={`btn sm ${v.account.account_type === "margin" ? "on" : ""}`} onClick={() => save({ account_type: "margin" })}>MARGIN</button>
          </span>
          <span className="k">Starting cash</span>
          <span className="v">{fmt(v.account.starting_cash)}</span>
        </div>
        <div className="section-h">COSTS</div>
        <div className="kv">
          {num("commission_per_trade", "Commission per trade ($)")}
          {num("commission_per_share", "Commission per share ($)")}
          {num("commission_per_contract", "Commission per option contract ($)")}
          {chk("reg_fees", "Apply SEC + FINRA TAF fees on sales", "SEC Section 31 fee on sale proceeds + FINRA Trading Activity Fee per share sold")}
          {num("sec_fee_rate", "SEC fee rate (× proceeds)", "Default 0.0000278 ($27.80 per $1M, 2024 schedule) — check the current rate")}
          {num("taf_per_share", "FINRA TAF per share ($)", "Default $0.000166 (2024 schedule)")}
          {num("taf_max", "FINRA TAF max per trade ($)", "Default $8.30 (2024 schedule)")}
        </div>
        <div className="section-h">RISK</div>
        <div className="kv">
          {chk("auto_liquidate", "Auto-liquidate on margin call", "If equity falls below maintenance, close all positions with market orders")}
        </div>
        <div style={{ marginTop: 6 }}>
          <button className="btn on" onClick={() => save()}>SAVE SETTINGS</button> {msg && <span className="muted">{msg}</span>}
        </div>
      </div>
      <div>
        <div className="section-h">DANGER ZONE</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 6, alignItems: "flex-start" }}>
          <button
            className="btn"
            onClick={async () => {
              const cash = prompt(`Reset “${v.account.name}”? All positions, orders, fills and history are deleted.\nStarting cash ($):`, String(v.account.starting_cash));
              if (cash === null) return;
              if (!confirm("Really reset this paper account?")) return;
              await post(`/api/paper/accounts/${id}/reset`, { starting_cash: Number(cash) });
              refresh();
            }}
          >
            RESET ACCOUNT…
          </button>
          <button
            className="btn"
            onClick={async () => {
              const n = prompt("Rename account", v.account.name);
              if (n) await save({ name: n });
            }}
          >
            RENAME…
          </button>
          <button
            className="btn"
            onClick={async () => {
              if (!confirm(`Delete paper account “${v.account.name}” and all its history?`)) return;
              await del(`/api/paper/accounts/${id}`);
              onDeleted();
            }}
          >
            DELETE ACCOUNT…
          </button>
        </div>
        <div className="section-h">SIMULATION RULES</div>
        <div className="desc muted" style={{ fontSize: 11 }}>{v.rules}</div>
      </div>
    </div>
  );
}


function Options({ v, base, tick, refresh, onStrat }: { v: View; base: string; tick: number; refresh: () => void; onStrat: (u: string) => void }) {
  const hist = useApi<{ combos: Combo[] }>(`${base}/combos?t=${tick}`, 15000);
  const [msg, setMsg] = useState<string | null>(null);
  const cols: Col<OptPos>[] = [
    { key: "contract", label: "Contract", kind: "text", width: 170, render: (p) => <span className="label">{p.underlying} {p.expiry} {p.strike} {p.kind.toUpperCase()}</span>, tip: (p) => p.contract },
    { key: "qty", label: "Contracts", kind: "num", width: 80, render: (p) => <span className={p.qty < 0 ? "down" : ""}>{fmt(p.qty, 0)}{p.qty < 0 ? " (short)" : ""}</span> },
    { key: "avg_cost", label: "Avg price", kind: "price", width: 80 },
    { key: "mark", label: "Mark", kind: "price", width: 80, render: (p) => (p.mark == null ? <span className="na" data-tip={p.mark_basis}>N/A</span> : <span>{fmt(p.mark)}</span>),
      tip: (p) => (p.quote ? `${p.mark_basis} · bid ${p.quote.bid ?? "—"} / ask ${p.quote.ask ?? "—"} · last ${p.quote.last ?? "—"}\nfetched ${fmtTime(p.quote.fetched, true)} · ${p.quote.source}\n${p.quote.delay}` : p.mark_basis) },
    { key: "market_value", label: "Value", kind: "num", width: 100, tip: () => "contracts × 100 × mark (computed)" },
    { key: "unrealized", label: "Unreal P&L", kind: "chg", width: 100, color: true, tip: () => "(mark − avg price) × contracts × 100 (computed)" },
    { key: "act", label: "", kind: "text", width: 90, get: () => null, render: (p) => (
      <button className="btn sm" onClick={async (e) => {
        e.stopPropagation();
        if (!confirm(`Close ${p.contract} at market (natural price, next regular session if closed)?`)) return;
        try { const r = await post<Combo>(`${base}/options/close`, { contract: p.contract }); setMsg(`Close order #${r.id}: ${r.status} — ${r.reason}`); refresh(); }
        catch (er: any) { setMsg(er.message); }
      }}>CLOSE</button>) },
  ];
  const combos = hist.data?.combos ?? [];
  const legsTxt = (c: Combo) => c.legs.map((l) => `${l.side.toUpperCase()} ${l.ratio * c.quantity} ${l.kind === "stock" ? "sh" : `${l.expiry} ${l.strike} ${l.kind.toUpperCase()}`}`).join(" · ");
  return (
    <div className="pad">
      <div className="toolbar" style={{ position: "static", padding: 0 }}>
        <span className="tag stale" data-tip={v.option_rules}>SIMULATED</span>
        <span className="label">OPTION POSITIONS</span>
        <span className="muted" data-tip={v.option_rules}>rules ⓘ</span>
        <span style={{ marginLeft: "auto" }} />
        <button className="btn sm" onClick={() => onStrat(v.option_positions[0]?.underlying ?? "SPY")}>NEW STRATEGY (STRAT)</button>
      </div>
      {msg && <div className="muted">{msg}</div>}
      {v.option_errors.map((e) => <div key={e} className="warn">⚠ {e}</div>)}
      {v.option_positions.length ? (
        <div style={{ height: Math.min(300, 60 + v.option_positions.length * 22) }}>
          <DataTable rows={v.option_positions} cols={cols} rowKey={(p) => p.contract} filename="paper-options" />
        </div>
      ) : <div className="empty">No option positions. Build one in STRAT and use SEND TO PAPER.</div>}
      {Object.entries(v.option_requirement_detail).map(([u, d]) => (
        <div key={u} className="muted">{u}: requirement {d.requirement == null ? "N/A" : `$${fmt(d.requirement)}`} — {d.detail}</div>
      ))}
      <div className="section-h" style={{ marginTop: 8 }}>COMBO ORDERS</div>
      {combos.length === 0 && <div className="empty">No combo orders yet</div>}
      {combos.map((c) => (
        <div key={c.id} style={{ display: "flex", gap: 8, alignItems: "baseline", borderBottom: "1px solid var(--line)", padding: "2px 0", flexWrap: "wrap" }}>
          <span className="muted">#{c.id}</span>
          <span className={c.status === "filled" ? "up" : c.status === "working" ? "label" : "muted"}>{c.status.toUpperCase()}</span>
          <span className="label">{c.underlying}</span>
          <span>{legsTxt(c)}</span>
          <span className="muted">{c.order_type === "limit" ? `limit ${fmtChg(c.limit_net)}` : "market"} · {c.tif}</span>
          {c.fill_net != null && <span>filled at {fmtChg(c.fill_net)} {ts(c.filled_at)}</span>}
          <span className="muted" style={{ flex: 1 }}>{c.reason}</span>
          {c.status === "working" && (
            <button className="btn sm" onClick={async () => { try { await del(`/api/paper/combos/${c.id}`); refresh(); hist.reload(); } catch (e: any) { setMsg(e.message); } }}>CANCEL</button>
          )}
        </div>
      ))}
    </div>
  );
}
