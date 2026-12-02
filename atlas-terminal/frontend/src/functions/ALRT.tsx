import { useState } from "react";
import { del, invalidate, post, put } from "../core/api";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtPct } from "../core/format";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Alert {
  id: number; symbol: string; kind: string; op: string; value: number; active: number; created: number; triggered_at: number | null;
  triggered_price: number | null; note: string | null; params: Record<string, any>; channels: { screen: boolean; ntfy: boolean; email: boolean };
  label: string; one_shot: boolean;
}
interface Ev { id: number; alert_id: number; kind: string; symbol: string; title: string; message: string; at: number; delivery: Record<string, string> }
interface Resp {
  alerts: Alert[]; kinds: Record<string, string>;
  kind_info: Record<string, { label: string; needs_ticker: boolean; one_shot: boolean }>;
  delivery: { ntfy: boolean; email: boolean; ntfy_server: string };
}

export function notificationState(): string {
  return typeof Notification === "undefined" ? "unsupported" : Notification.permission;
}

function describe(a: Alert): string {
  const p = a.params || {};
  switch (a.kind) {
    case "ma_cross": return `crosses ${p.direction === "above" ? "above" : p.direction === "below" ? "below" : "above/below"} ${p.ma ?? 200}-day MA`;
    case "volume_spike": return `volume ≥ ${p.multiple ?? a.value}× 3-month avg`;
    case "earnings_soon": return `earnings within ${p.days ?? a.value} days (holdings)`;
    case "insider_buy": return `insider purchase ≥ $${fmt(p.min_value ?? a.value, 0)} (holdings)`;
    case "filing_13f": return `new 13F from CIK ${p.cik}`;
    case "fred_release": return `new data for ${p.series}`;
    case "paper_fill": return "paper fills / rejections / margin calls";
    case "high_52w": case "low_52w": return a.label;
    default: return `${a.op} ${a.value}`;
  }
}

export default function ALRT({ ticker }: FnProps) {
  const { data, error, loading, reload } = useApi<Resp>("/api/alerts", 10000);
  const ev = useApi<{ events: Ev[] }>("/api/alerts/events?limit=300", 15000);
  const tracked = useApi<{ funds: { cik: number; name: string }[] }>("/api/inst/tracked");
  const [tab, setTab] = useState<"ALERTS" | "HISTORY">("ALERTS");
  const [f, setF] = useState<Record<string, string>>({ symbol: ticker || "", kind: "above", value: "", note: "", ma: "200", direction: "any", days: "7", cik: "", series: "CPIAUCSL" });
  const [ch, setCh] = useState({ ntfy: false, email: false });
  const [msg, setMsg] = useState<string | null>(null);
  const [perm, setPerm] = useState(notificationState());
  const syms = Array.from(new Set((data?.alerts || []).filter((a) => a.active && data?.kind_info[a.kind]?.needs_ticker).map((a) => a.symbol)));
  const live = useLiveQuotes(syms);
  if (loading && !data) return <Loading what="alerts" />;
  if (error && !data) return <ErrorBox error={error} what="alerts" />;
  if (!data) return null;
  const info = data.kind_info[f.kind];
  const refresh = () => { invalidate("/api/alerts"); reload(); ev.reload(); };

  const add = async () => {
    const k = f.kind;
    const params: Record<string, any> = {};
    let value: number | null = f.value ? Number(f.value) : null;
    if (k === "ma_cross") Object.assign(params, { ma: Number(f.ma), direction: f.direction });
    if (k === "volume_spike") params.multiple = Number(f.value || 2), value = Number(f.value || 2);
    if (k === "earnings_soon") params.days = Number(f.days), value = Number(f.days);
    if (k === "insider_buy") params.min_value = Number(f.value || 0);
    if (k === "filing_13f") params.cik = Number(f.cik);
    if (k === "fred_release") params.series = f.series.toUpperCase().trim();
    try {
      await post("/api/alerts", { symbol: info?.needs_ticker ? f.symbol.trim().toUpperCase() : null, kind: k, value, note: f.note || null, params, channels: ch });
      setF({ ...f, value: "", note: "" });
      setMsg(null);
      refresh();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const toggleCh = async (a: Alert, key: "ntfy" | "email") => {
    await put(`/api/alerts/${a.id}/channels`, { ntfy: key === "ntfy" ? !a.channels.ntfy : a.channels.ntfy, email: key === "email" ? !a.channels.email : a.channels.email });
    refresh();
  };
  const cols: Col<Alert>[] = [
    { key: "status", label: "Status", kind: "text", width: 96, get: (a) => (a.active ? "ACTIVE" : a.one_shot && a.triggered_at ? "TRIGGERED" : "PAUSED"),
      render: (a) => <span className={a.active ? "up" : "label"}>{a.active ? "● ACTIVE" : a.one_shot && a.triggered_at ? "✓ TRIGGERED" : "Ⅱ PAUSED"}</span> },
    { key: "symbol", label: "Target", kind: "text", width: 90, render: (a) => <span className="label">{a.symbol}</span> },
    { key: "cond", label: "Condition", kind: "text", width: 250, get: (a) => describe(a) },
    { key: "last", label: "Last", kind: "price", width: 80, get: (a) => live[a.symbol]?.data?.last ?? null,
      render: (a) => { const v = live[a.symbol]?.data?.last; return !data.kind_info[a.kind]?.needs_ticker ? <span className="muted">—</span> : v == null ? <span className="muted">…</span> : <span>{fmt(v)}</span>; } },
    { key: "chg", label: "Day %", kind: "pct", width: 70, get: (a) => live[a.symbol]?.data?.change_pct ?? null,
      render: (a) => { const v = live[a.symbol]?.data?.change_pct; return v == null ? <span className="muted"> </span> : <span className={cls(v)}>{fmtPct(v)}</span>; } },
    { key: "ch", label: "Deliver to", kind: "text", width: 170, get: (a) => [a.channels.ntfy && "phone", a.channels.email && "email"].filter(Boolean).join(", "),
      render: (a) => (
        <span style={{ display: "inline-flex", gap: 4 }}>
          <span className="muted">screen</span>
          <button className={`btn sm ${a.channels.ntfy ? "on" : ""}`} onClick={(e) => { e.stopPropagation(); toggleCh(a, "ntfy"); }} data-tip={data.delivery.ntfy ? "phone push via ntfy" : "set NTFY_TOPIC in .env first"}>PHONE</button>
          <button className={`btn sm ${a.channels.email ? "on" : ""}`} onClick={(e) => { e.stopPropagation(); toggleCh(a, "email"); }} data-tip={data.delivery.email ? "email via your SMTP server" : "set SMTP_* and ALERT_EMAIL_TO in .env first"}>EMAIL</button>
        </span>) },
    { key: "triggered_at", label: "Last triggered", kind: "text", width: 150, get: (a) => (a.triggered_at ? new Date(a.triggered_at * 1000).toLocaleString() : null) },
    { key: "note", label: "Note", kind: "text", width: 150 },
  ];
  const evCols: Col<Ev>[] = [
    { key: "at", label: "Time", kind: "text", width: 150, get: (e) => new Date(e.at * 1000).toLocaleString() },
    { key: "title", label: "Alert", kind: "text", width: 300 },
    { key: "message", label: "Details (source)", kind: "text", width: 460 },
    { key: "delivery", label: "Delivery", kind: "text", width: 220, get: (e) => Object.entries(e.delivery).map(([k, v]) => `${k}: ${v}`).join(" · ") },
  ];
  const toolbar = (
    <>
      <div className="toolbar">
        {(["ALERTS", "HISTORY"] as const).map((t) => <button key={t} className={`btn sm ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>{t}</button>)}
        <span className="muted">|</span>
        <select className="inp" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
          {Object.entries(data.kind_info).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        {info?.needs_ticker && <input className="inp" style={{ width: 70 }} placeholder="TICKER" value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value.toUpperCase() })} />}
        {["above", "below", "pct_up", "pct_down"].includes(f.kind) && <input className="inp" style={{ width: 70 }} placeholder="value" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} />}
        {f.kind === "ma_cross" && (<>
          <select className="inp" value={f.ma} onChange={(e) => setF({ ...f, ma: e.target.value })}><option value="50">50-day</option><option value="200">200-day</option></select>
          <select className="inp" value={f.direction} onChange={(e) => setF({ ...f, direction: e.target.value })}><option value="any">either way</option><option value="above">upward</option><option value="below">downward</option></select>
        </>)}
        {f.kind === "volume_spike" && <input className="inp" style={{ width: 60 }} placeholder="N× (2)" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} />}
        {f.kind === "earnings_soon" && <><span className="muted">days</span><input className="inp" style={{ width: 44 }} value={f.days} onChange={(e) => setF({ ...f, days: e.target.value })} /></>}
        {f.kind === "insider_buy" && <><span className="muted">min $</span><input className="inp" style={{ width: 80 }} placeholder="100000" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} /></>}
        {f.kind === "filing_13f" && (
          <select className="inp" value={f.cik} onChange={(e) => setF({ ...f, cik: e.target.value })}>
            <option value="">choose a tracked fund…</option>
            {(tracked.data?.funds ?? []).map((x) => <option key={x.cik} value={x.cik}>{x.name}</option>)}
          </select>
        )}
        {f.kind === "fred_release" && <input className="inp" style={{ width: 100 }} placeholder="FRED series" value={f.series} onChange={(e) => setF({ ...f, series: e.target.value.toUpperCase() })} />}
        <input className="inp" style={{ width: 110 }} placeholder="note (optional)" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
        <label data-tip={data.delivery.ntfy ? "also push to your phone (ntfy)" : "set NTFY_TOPIC in .env to enable"}><input type="checkbox" disabled={!data.delivery.ntfy} checked={ch.ntfy} onChange={(e) => setCh({ ...ch, ntfy: e.target.checked })} /> phone</label>
        <label data-tip={data.delivery.email ? "also email (your SMTP)" : "set SMTP_HOST, SMTP_USER, SMTP_PASSWORD and ALERT_EMAIL_TO in .env to enable"}><input type="checkbox" disabled={!data.delivery.email} checked={ch.email} onChange={(e) => setCh({ ...ch, email: e.target.checked })} /> email</label>
        <button className="btn" onClick={add}>ADD ALERT</button>
        {msg && <span className="down">{msg}</span>}
      </div>
      <div className="toolbar" style={{ position: "static" }}>
        <span className="muted">delivery:</span>
        <span>screen ✓</span>
        <span>browser {perm === "granted" ? "✓" : perm}</span>
        {perm !== "granted" && perm !== "unsupported" && <button className="btn sm" onClick={async () => setPerm(await Notification.requestPermission())}>ENABLE BROWSER NOTIFICATIONS</button>}
        <span className={data.delivery.ntfy ? "up" : "muted"} data-tip="Free phone push: install the ntfy app, subscribe to a long random topic and put it in .env as NTFY_TOPIC">phone (ntfy) {data.delivery.ntfy ? "✓" : "— set NTFY_TOPIC"}</span>
        {data.delivery.ntfy && <button className="btn sm" onClick={async () => setMsg((await post<{ result: string }>("/api/alerts/test/ntfy", {})).result)}>TEST</button>}
        <span className={data.delivery.email ? "up" : "muted"}>email {data.delivery.email ? "✓" : "— set SMTP_* in .env"}</span>
        {data.delivery.email && <button className="btn sm" onClick={async () => setMsg((await post<{ result: string }>("/api/alerts/test/email", {})).result)}>TEST</button>}
        <span className="muted" style={{ marginLeft: "auto" }}>Alerts run only while {document.title} is running (optional: start it at login — see README)</span>
      </div>
    </>
  );
  if (tab === "HISTORY") {
    return <DataTable rows={ev.data?.events ?? []} cols={evCols} rowKey={(e) => String(e.id)} filename="alert-history" toolbar={toolbar} emptyText="No alerts have triggered yet" />;
  }
  return (
    <DataTable
      rows={data.alerts} cols={cols} rowKey={(a) => String(a.id)} filename="alerts" toolbar={toolbar} emptyText="No alerts yet"
      onActivate={async (a) => {
        if (a.one_shot && !a.active) await post(`/api/alerts/${a.id}/rearm`, {});
        else await put(`/api/alerts/${a.id}/active`, { active: !a.active });
        refresh();
      }}
      onKey={async (e, a) => { if ((e.key === "Delete" || e.key === "Backspace") && a && confirm(`Delete alert on ${a.symbol}?`)) { await del(`/api/alerts/${a.id}`); refresh(); } }}
      footer={<span className="muted">Price alerts fire once (Enter: re-arm); the others keep watching and log every event (Enter: pause/resume) · Del: delete</span>}
    />
  );
}
