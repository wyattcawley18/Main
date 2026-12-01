import { useMemo, useState } from "react";
import { useApi } from "../core/hooks";
import { fmt, fmtBig, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Row {
  date: string;
  hour: string | null;
  symbol: string;
  name: string | null;
  exchange: string | null;
  listed: boolean;
  eps_est: number | null;
  eps_actual: number | null;
  rev_est: number | null;
  rev_actual: number | null;
  quarter: number | null;
  year: number | null;
}

export default function CAL({ panel }: FnProps) {
  const [week, setWeek] = useState<"this" | "next">("this");
  const [listedOnly, setListedOnly] = useState(true);
  const [withEst, setWithEst] = useState(false);
  const [q, setQ] = useState("");
  const [day, setDay] = useState<string | null>(null);
  const { data, error, loading } = useApi<{ rows: Row[]; meta: Meta; start: string; end: string }>(`/api/cal?week=${week}`, 30 * 60 * 1000);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);
  const days = useMemo(() => Array.from(new Set((data?.rows || []).map((r) => r.date))).sort(), [data]);
  const rows = useMemo(() => {
    let r = data?.rows || [];
    if (listedOnly) r = r.filter((x) => x.listed);
    if (withEst) r = r.filter((x) => x.eps_est != null);
    if (day) r = r.filter((x) => x.date === day);
    if (q.trim()) {
      const t = q.toLowerCase();
      r = r.filter((x) => x.symbol.toLowerCase().includes(t) || (x.name || "").toLowerCase().includes(t));
    }
    return r;
  }, [data, listedOnly, withEst, day, q]);
  const tip = () => metaTip(data?.meta);
  const cols: Col<Row>[] = [
    { key: "date", label: "Date", kind: "text", width: 92 },
    { key: "hour", label: "Time", kind: "text", width: 100 },
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (r) => <span className="label">{r.symbol}</span> },
    { key: "name", label: "Company", kind: "text", width: 220 },
    { key: "period", label: "Fiscal Q", kind: "text", width: 70, get: (r) => (r.quarter ? `Q${r.quarter} ${r.year}` : null) },
    { key: "eps_est", label: "EPS est", kind: "num", width: 80, tip },
    { key: "eps_actual", label: "EPS act", kind: "num", width: 80, tip, render: (r) => (r.eps_actual == null ? <span className="muted">—</span> : <span className={r.eps_est != null ? (r.eps_actual >= r.eps_est ? "up" : "down") : ""}>{fmt(r.eps_actual)}</span>) },
    { key: "rev_est", label: "Rev est", kind: "big", width: 90, tip },
    { key: "rev_actual", label: "Rev act", kind: "big", width: 90, tip, render: (r) => (r.rev_actual == null ? <span className="muted">—</span> : <span>{fmtBig(r.rev_actual)}</span>) },
    { key: "exchange", label: "Exch", kind: "text", width: 70 },
  ];
  const toolbar = (
    <div className="toolbar">
      <button className={`btn sm ${week === "this" ? "on" : ""}`} onClick={() => { setWeek("this"); setDay(null); }}>THIS WEEK</button>
      <button className={`btn sm ${week === "next" ? "on" : ""}`} onClick={() => { setWeek("next"); setDay(null); }}>NEXT WEEK</button>
      <span className="muted">|</span>
      <button className={`btn sm ${day === null ? "on" : ""}`} onClick={() => setDay(null)}>ALL DAYS</button>
      {days.map((d) => (
        <button key={d} className={`btn sm ${day === d ? "on" : ""}`} onClick={() => setDay(d)}>
          {new Date(d + "T12:00:00").toLocaleDateString("en-US", { weekday: "short" })} {d.slice(5)}
        </button>
      ))}
      <span className="muted">|</span>
      <label><input type="checkbox" checked={listedOnly} onChange={(e) => setListedOnly(e.target.checked)} /> NYSE/Nasdaq only</label>
      <label><input type="checkbox" checked={withEst} onChange={(e) => setWithEst(e.target.checked)} /> with estimate</label>
      <input className="inp" style={{ width: 110 }} placeholder="filter" value={q} onChange={(e) => setQ(e.target.value)} />
    </div>
  );
  if (loading && !data) return (<>{toolbar}<Loading what="earnings calendar" /></>);
  if (error && !data) return (<>{toolbar}<ErrorBox error={error} what="earnings calendar" /></>);
  return (
    <DataTable
      rows={rows}
      cols={cols}
      rowKey={(r, i) => `${r.symbol}-${r.date}-${i}`}
      filename={`earnings-${week}-week`}
      toolbar={toolbar}
      onSelect={(r) => r && setTicker(panel, r.symbol)}
      onActivate={(r) => run(panel, `${r.symbol} EST`)}
      footer={<span className="muted">{data?.meta.source} · {data?.start} → {data?.end} · Enter: EST</span>}
    />
  );
}
