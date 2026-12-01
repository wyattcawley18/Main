import { useState } from "react";
import { del, invalidate, post } from "../core/api";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtPct } from "../core/format";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Alert {
  id: number;
  symbol: string;
  kind: string;
  op: string;
  value: number;
  active: number;
  created: number;
  triggered_at: number | null;
  triggered_price: number | null;
  note: string | null;
}

export function notificationState(): string {
  return typeof Notification === "undefined" ? "unsupported" : Notification.permission;
}

export default function ALRT({ ticker }: FnProps) {
  const { data, error, loading, reload } = useApi<{ alerts: Alert[]; kinds: Record<string, string> }>("/api/alerts", 10000);
  const [form, setForm] = useState({ symbol: ticker || "", kind: "above", value: "", note: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [perm, setPerm] = useState(notificationState());
  const syms = Array.from(new Set((data?.alerts || []).filter((a) => a.active).map((a) => a.symbol)));
  const live = useLiveQuotes(syms);
  if (loading && !data) return <Loading what="alerts" />;
  if (error && !data) return <ErrorBox error={error} what="alerts" />;
  if (!data) return null;

  const add = async () => {
    try {
      await post("/api/alerts", { symbol: form.symbol.trim().toUpperCase(), kind: form.kind, value: Number(form.value), note: form.note || null });
      setForm({ ...form, value: "", note: "" });
      setMsg(null);
      invalidate("/api/alerts");
      reload();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const cols: Col<Alert>[] = [
    { key: "status", label: "Status", kind: "text", width: 90, get: (a) => (a.active ? "ACTIVE" : "TRIGGERED"), render: (a) => <span className={a.active ? "up" : "label"}>{a.active ? "● ACTIVE" : "✓ TRIGGERED"}</span> },
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (a) => <span className="label">{a.symbol}</span> },
    { key: "op", label: "Condition", kind: "text", width: 140, get: (a) => `${a.op} ${a.value}` },
    { key: "last", label: "Last", kind: "price", width: 84, get: (a) => (a.active ? live[a.symbol]?.data?.last ?? null : null), render: (a) => { const v = live[a.symbol]?.data?.last; return !a.active ? <span className="muted">—</span> : v == null ? <span className="muted">…</span> : <span>{fmt(v)}</span>; } },
    { key: "chg", label: "Day %", kind: "pct", width: 72, get: (a) => live[a.symbol]?.data?.change_pct ?? null, render: (a) => { const v = live[a.symbol]?.data?.change_pct; return v == null ? <span className="muted">{a.active ? "…" : ""}</span> : <span className={cls(v)}>{fmtPct(v)}</span>; } },
    { key: "triggered_at", label: "Triggered", kind: "text", width: 150, get: (a) => (a.triggered_at ? new Date(a.triggered_at * 1000).toLocaleString() : null), render: (a) => <span className="muted">{a.triggered_at ? `${new Date(a.triggered_at * 1000).toLocaleString()} @ ${fmt(a.triggered_price)}` : "—"}</span> },
    { key: "note", label: "Note", kind: "text", width: 180 },
    { key: "created", label: "Created", kind: "text", width: 150, get: (a) => new Date(a.created * 1000).toLocaleString() },
  ];
  return (
    <DataTable
      rows={data.alerts}
      cols={cols}
      rowKey={(a) => String(a.id)}
      filename="alerts"
      onActivate={async (a) => { if (!a.active) { await post(`/api/alerts/${a.id}/rearm`, {}); invalidate("/api/alerts"); reload(); } }}
      onKey={async (e, a) => { if ((e.key === "Delete" || e.key === "Backspace") && a) { await del(`/api/alerts/${a.id}`); invalidate("/api/alerts"); reload(); } }}
      emptyText="No alerts yet"
      toolbar={
        <div className="toolbar">
          <input className="inp" style={{ width: 70 }} placeholder="TICKER" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase() })} />
          <select className="inp" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            {Object.entries(data.kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input className="inp" style={{ width: 70 }} placeholder="value" value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} onKeyDown={(e) => e.key === "Enter" && add()} />
          <input className="inp" style={{ width: 130 }} placeholder="note (optional)" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
          <button className="btn" onClick={add}>ADD ALERT</button>
          {msg && <span className="down">{msg}</span>}
          <span style={{ marginLeft: "auto" }} />
          {perm !== "granted" && perm !== "unsupported" && (
            <button className="btn" onClick={async () => setPerm(await Notification.requestPermission())}>ENABLE BROWSER NOTIFICATIONS</button>
          )}
          <span className="muted">notifications: {perm}</span>
        </div>
      }
      footer={<span className="muted">Checked every 5 s while {document.title} is running · Enter on a triggered alert: re-arm · Del: delete</span>}
    />
  );
}
