import { useState } from "react";
import { del, post, invalidate } from "../core/api";
import { useApi } from "../core/hooks";
import { fmtTime, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { ApiError } from "../core/api";
import type { FnProps } from ".";

interface Row {
  symbol: string;
  name: string;
  last: number | null;
  change_pct: number | null;
  market_cap: number | null;
  pe: number | null;
  fwd_pe: number | null;
  pb: number | null;
  div_yield: number | null;
  volume: number | null;
  avg_volume_3m: number | null;
  ret_52w: number | null;
  exchange: string;
  as_of: string | null;
}
interface Result {
  rows: Row[];
  total: number | null;
  meta: Meta;
  engine: string;
}
interface MetaResp {
  sectors: string[];
  exchanges: Record<string, string>;
  sorts: string[];
  screens: { name: string; criteria: Record<string, any>; sort: string; asc: boolean }[];
}

const FIELDS: [string, string, string][] = [
  ["market_cap", "Market cap ($B)", "B"],
  ["price", "Price ($)", ""],
  ["pe", "P/E (TTM)", ""],
  ["pb", "P/B", ""],
  ["div_yield", "Div yield (%)", ""],
  ["rev_growth", "Revenue growth 1Y (%)", ""],
  ["beta", "Beta", ""],
  ["chg_pct", "Today % change", ""],
];

export default function SCR({ panel }: FnProps) {
  const meta = useApi<MetaResp>("/api/scr/meta");
  const [c, setC] = useState<Record<string, string>>({ market_cap_min: "10" });
  const [sector, setSector] = useState("");
  const [exchange, setExchange] = useState("");
  const [sort, setSort] = useState("market_cap");
  const [asc, setAsc] = useState(false);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);

  const criteria = () => {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(c)) {
      if (v === "" || v == null || isNaN(Number(v))) continue;
      out[k] = k.startsWith("market_cap") ? Number(v) * 1e9 : Number(v);
    }
    if (c.avg_vol_min) out.avg_vol_min = Number(c.avg_vol_min);
    if (sector) out.sector = sector;
    if (exchange) out.exchange = [exchange];
    return out;
  };
  const go = async () => {
    setBusy(true);
    setErr(null);
    try {
      setRes(await post<Result>("/api/scr/run", { criteria: criteria(), sort, asc, limit: 250 }));
    } catch (e) {
      setErr(e as ApiError);
    } finally {
      setBusy(false);
    }
  };
  const saveScreen = async () => {
    const name = prompt("Save screen as");
    if (!name) return;
    await post("/api/scr/screens", { name, criteria: criteria(), sort, asc });
    invalidate("/api/scr/meta");
    meta.reload();
  };
  const load = (s: MetaResp["screens"][number]) => {
    const next: Record<string, string> = {};
    for (const [k, v] of Object.entries(s.criteria)) {
      if (k === "sector" || k === "exchange") continue;
      next[k] = String(k.startsWith("market_cap") ? Number(v) / 1e9 : v);
    }
    setC(next);
    setSector(s.criteria.sector || "");
    setExchange(Array.isArray(s.criteria.exchange) ? s.criteria.exchange[0] : "");
    setSort(s.sort);
    setAsc(s.asc);
  };
  const inp = (k: string) => (
    <input className="inp" style={{ width: 62 }} value={c[k] ?? ""} onChange={(e) => setC({ ...c, [k]: e.target.value })} onKeyDown={(e) => e.key === "Enter" && go()} />
  );
  const tip = () => (res ? metaTip(res.meta) : "");
  const cols: Col<Row>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (r) => <span className="label">{r.symbol}</span> },
    { key: "name", label: "Name", kind: "text", width: 200 },
    { key: "last", label: "Last", kind: "price", width: 80, tip },
    { key: "change_pct", label: "Chg %", kind: "pct", width: 72, color: true, tip },
    { key: "market_cap", label: "Mkt Cap", kind: "big", width: 86, tip },
    { key: "pe", label: "P/E", kind: "ratio", width: 66, tip },
    { key: "fwd_pe", label: "Fwd P/E", kind: "ratio", width: 70, tip },
    { key: "pb", label: "P/B", kind: "ratio", width: 60, tip },
    { key: "div_yield", label: "Yield %", kind: "num", width: 66, tip },
    { key: "ret_52w", label: "52W %", kind: "pct", width: 72, color: true, tip },
    { key: "volume", label: "Volume", kind: "int", width: 100, tip },
    { key: "avg_volume_3m", label: "Avg Vol 3M", kind: "int", width: 100, tip },
    { key: "exchange", label: "Exch", kind: "text", width: 90 },
  ];

  const form = (
    <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))", gap: "3px 16px" }}>
        {FIELDS.map(([k, label]) => (
          <div key={k} style={{ display: "flex", gap: 4, alignItems: "center" }}>
            <span className="label" style={{ width: 140 }}>{label}</span>
            {inp(`${k}_min`)}
            <span className="muted">–</span>
            {inp(`${k}_max`)}
          </div>
        ))}
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <span className="label" style={{ width: 140 }}>Net margin ≥ (%)</span>
          {inp("net_margin_min")}
        </div>
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <span className="label" style={{ width: 140 }}>ROE ≥ (%)</span>
          {inp("roe_min")}
        </div>
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <span className="label" style={{ width: 140 }}>Avg volume ≥</span>
          {inp("avg_vol_min")}
        </div>
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <span className="label" style={{ width: 140 }}>Sector</span>
          <select className="inp" value={sector} onChange={(e) => setSector(e.target.value)}>
            <option value="">any</option>
            {meta.data?.sectors.map((s) => <option key={s}>{s}</option>)}
          </select>
        </div>
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <span className="label" style={{ width: 140 }}>Exchange</span>
          <select className="inp" value={exchange} onChange={(e) => setExchange(e.target.value)}>
            <option value="">any US</option>
            {Object.entries(meta.data?.exchanges || {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <span className="label" style={{ width: 140 }}>Sort by</span>
          <select className="inp" value={sort} onChange={(e) => setSort(e.target.value)}>
            {meta.data?.sorts.map((s) => <option key={s}>{s}</option>)}
          </select>
          <button className="btn sm" onClick={() => setAsc(!asc)}>{asc ? "ASC" : "DESC"}</button>
        </div>
      </div>
      <div style={{ display: "flex", gap: 6, marginTop: 5, alignItems: "center", flexWrap: "wrap" }}>
        <button className="btn on" onClick={go} disabled={busy}>{busy ? "RUNNING…" : "RUN SCREEN ⏎"}</button>
        <button className="btn" onClick={() => { setC({}); setSector(""); setExchange(""); }}>CLEAR</button>
        <button className="btn" onClick={saveScreen}>SAVE SCREEN</button>
        {meta.data?.screens.map((s) => (
          <span key={s.name} style={{ display: "inline-flex" }}>
            <button className="btn sm" onClick={() => load(s)} data-tip={JSON.stringify(s.criteria)}>{s.name}</button>
            <button className="btn sm" onClick={async () => { await del(`/api/scr/screens/${encodeURIComponent(s.name)}`); invalidate("/api/scr/meta"); meta.reload(); }} data-tip="Delete saved screen">×</button>
          </span>
        ))}
        <span style={{ marginLeft: "auto" }} className="muted">
          {res ? `${res.total ?? res.rows.length} matches (showing ${res.rows.length}) · ${res.meta.source} · ${fmtTime(res.meta.as_of || res.meta.fetched_at)}` : "Yahoo equity screener (FMP's screener is paid-only)"}
        </span>
      </div>
    </div>
  );

  if (meta.loading && !meta.data) return <Loading what="screener" />;
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      {form}
      {err && <ErrorBox error={err} what="screen" />}
      <div style={{ flex: 1, minHeight: 0 }}>
        {res ? (
          <DataTable rows={res.rows} cols={cols} rowKey={(r) => r.symbol} filename="screen" onSelect={(r) => r && setTicker(panel, r.symbol)} onActivate={(r) => run(panel, `${r.symbol} DES`)} emptyText="No matches" footer={<span className="muted">Select: send to linked panels · Enter: DES</span>} />
        ) : (
          <div className="empty">Set criteria and press RUN SCREEN. Blank fields are ignored.</div>
        )}
      </div>
    </div>
  );
}

