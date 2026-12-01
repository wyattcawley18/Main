import { useMemo, useState } from "react";
import { put } from "../core/api";
import { useApi } from "../core/hooks";
import { fmt, fmtBig, fmtInt } from "../core/format";
import { useStore } from "../core/store";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Tx {
  id: number;
  accession: string;
  filed: string;
  tx_date: string | null;
  ticker: string | null;
  issuer: string;
  owner: string;
  roles: string | null;
  title: string | null;
  code: string;
  code_desc: string;
  acq_disp: string;
  shares: number | null;
  price: number | null;
  value: number | null;
  owned_after: number | null;
  ownership: string | null;
  security: string | null;
  derivative: number;
  cluster: boolean;
  issuer_cik: number;
}
interface Cluster {
  ticker: string;
  issuer: string;
  insiders: number;
  total_value: number | null;
  first: string;
  last: string;
}
interface Resp {
  rows: Tx[];
  clusters: Cluster[];
  coverage: { first_filed: string | null; last_filed: string | null; filings: number; errors: number; transactions: number };
  collector: { running: boolean; last_poll: string | null; last_error: string | null; backfill: Record<string, string>; parsed: number };
  alert: { enabled: boolean; min_value: number };
  source: string;
  note?: string;
}

const CODES = [
  ["P", "PURCHASES"],
  ["S", "SALES"],
  ["ALL", "ALL CODES"],
] as const;

export default function INSD({ ticker, panel }: FnProps) {
  const [code, setCode] = useState<string>("P");
  const [minValue, setMinValue] = useState("0");
  const [scope, setScope] = useState("all");
  const [days, setDays] = useState(30);
  const [clusters, setClusters] = useState(false);
  const [deriv, setDeriv] = useState(false);
  const [onlyTicker, setOnlyTicker] = useState<boolean>(!!ticker);
  const qs =
    `code=${code}&min_value=${Number(minValue) || 0}&scope=${scope}&days=${days}&clusters=${clusters}&derivative=${deriv}` +
    (onlyTicker && ticker ? `&ticker=${encodeURIComponent(ticker)}` : "");
  const { data, error, loading, reload } = useApi<Resp>(`/api/insd?${qs}`, 60000);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);
  const cols: Col<Tx>[] = useMemo(
    () => [
      { key: "filed", label: "Filed", kind: "text", width: 88 },
      { key: "tx_date", label: "Trade date", kind: "text", width: 88 },
      {
        key: "ticker",
        label: "Ticker",
        kind: "text",
        width: 70,
        render: (r) => (r.ticker ? <span className="label">{r.ticker}{r.cluster ? " ◆" : ""}</span> : <span className="na" data-tip="The filing did not include a trading symbol">N/A</span>),
        tip: (r) => (r.cluster ? "Cluster: 3+ different insiders bought on the open market in the last 30 days" : undefined),
      },
      { key: "issuer", label: "Issuer", kind: "text", width: 180 },
      { key: "owner", label: "Insider", kind: "text", width: 170 },
      { key: "roles", label: "Role", kind: "text", width: 140, get: (r) => [r.roles, r.title].filter(Boolean).join(" · ") || null },
      {
        key: "code_desc",
        label: "Transaction",
        kind: "text",
        width: 150,
        render: (r) => (
          <span className={r.code === "P" ? "up" : r.code === "S" ? "down" : "muted"}>{r.code_desc}</span>
        ),
        tip: (r) => `SEC code ${r.code} · ${r.acq_disp === "A" ? "acquired" : "disposed"}${r.derivative ? " · derivative security" : ""}${r.security ? `\n${r.security}` : ""}\nAccession ${r.accession}`,
      },
      { key: "shares", label: "Shares", kind: "int", width: 100 },
      {
        key: "price",
        label: "Price",
        kind: "price",
        width: 80,
        render: (r) => (r.price == null ? <span className="na" data-tip="No price reported on the filing (awards, gifts, tax withholding…)">N/A</span> : <span>{fmt(r.price)}</span>),
      },
      {
        key: "value",
        label: "Value $",
        kind: "big",
        width: 90,
        render: (r) => (r.value == null ? <span className="na" data-tip="Needs both shares and price from the filing">N/A</span> : <span>{fmtBig(r.value)}</span>),
        tip: (r) => (r.value == null ? undefined : `computed: shares × price = ${fmtInt(r.shares)} × ${fmt(r.price)}\nSource: SEC Form 4 filed ${r.filed}`),
      },
      {
        key: "owned_after",
        label: "Owned after",
        kind: "int",
        width: 116,
        render: (r) => (r.owned_after == null ? <span className="na">N/A</span> : <span>{fmtInt(r.owned_after)}{r.ownership === "I" ? " (ind.)" : ""}</span>),
        tip: (r) => (r.ownership === "I" ? "Held indirectly (trust, family member, fund…)" : undefined),
      },
    ],
    [],
  );
  const backfillTip = data ? Object.entries(data.collector.backfill).map(([k, v]) => `${k}: ${v}`).join("\n") : "";
  const toolbar = (
    <>
      <div className="toolbar">
        {CODES.map(([k, l]) => (
          <button key={k} className={`btn sm ${code === k ? "on" : ""}`} onClick={() => setCode(k)}>{l}</button>
        ))}
        <span className="muted">min $</span>
        <input className="inp" style={{ width: 80 }} value={minValue} onChange={(e) => setMinValue(e.target.value)} />
        <select className="inp" value={scope} onChange={(e) => setScope(e.target.value)}>
          <option value="all">all companies</option>
          <option value="holdings">my holdings (PORT + paper)</option>
          <option value="watchlists">my watchlists</option>
          <option value="mine">holdings + watchlists</option>
        </select>
        <select className="inp" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[1, 7, 30, 90].map((d) => <option key={d} value={d}>last {d}d</option>)}
        </select>
        <label><input type="checkbox" checked={clusters} onChange={(e) => setClusters(e.target.checked)} /> cluster buys only</label>
        <label><input type="checkbox" checked={deriv} onChange={(e) => setDeriv(e.target.checked)} /> incl. derivatives</label>
        {ticker && <label><input type="checkbox" checked={onlyTicker} onChange={(e) => setOnlyTicker(e.target.checked)} /> {ticker} only</label>}
      </div>
      {data && (
        <div className="toolbar" style={{ position: "static" }}>
          <span
            className="muted"
            data-tip={`${data.source}\nBackfill (last 3 business days):\n${backfillTip || "starting"}\nLast live poll: ${data.collector.last_poll ?? "—"}${data.collector.last_error ? `\nLast error: ${data.collector.last_error}` : ""}${data.coverage.errors ? `\n${data.coverage.errors} filings could not be parsed` : ""}`}
          >
            Collected {fmtInt(data.coverage.filings)} filings · {fmtInt(data.coverage.transactions)} transactions · filed {data.coverage.first_filed ?? "—"} → {data.coverage.last_filed ?? "—"} {data.collector.running ? "· collecting ●" : "· collector stopped"} ⓘ
          </span>
          <span style={{ marginLeft: "auto" }} />
          <AlertCfg key={`${data.alert.enabled}-${data.alert.min_value}`} cfg={data.alert} onSaved={reload} />
        </div>
      )}
      {data && data.clusters.length > 0 && (
        <div className="toolbar" style={{ position: "static" }}>
          <span className="label">◆ CLUSTER BUYS (3+ insiders, 30d):</span>
          {data.clusters.slice(0, 12).map((c) => (
            <button
              key={c.ticker}
              className="btn sm"
              onClick={() => setTicker(panel, c.ticker)}
              data-tip={`${c.issuer}\n${c.insiders} insiders · ${c.total_value == null ? "value N/A" : `$${fmtBig(c.total_value)}`} · ${c.first} → ${c.last}`}
            >
              {c.ticker} ×{c.insiders}
            </button>
          ))}
        </div>
      )}
    </>
  );
  if (loading && !data) return (<>{toolbar}<Loading what="insider transactions" /></>);
  if (error && !data) return (<>{toolbar}<ErrorBox error={error} what="insider feed" /></>);
  if (!data) return toolbar;
  return (
    <DataTable
      rows={data.rows}
      cols={cols}
      rowKey={(r) => String(r.id)}
      filename="insider-transactions"
      toolbar={toolbar}
      onSelect={(r) => { if (r?.ticker && onlyTicker === false) setTicker(panel, r.ticker); }}
      onActivate={(r) => { if (r.ticker) run(panel, `${r.ticker} OWN`); }}
      emptyText={data.note || (data.coverage.filings ? "No transactions match these filters in the collected window" : "Collecting the first Form 4 filings from SEC EDGAR…")}
      footer={<span className="muted">SEC Form 4 · coverage grows while the terminal runs · Enter: open OWN for the selected company</span>}
    />
  );
}

function AlertCfg({ cfg, onSaved }: { cfg: { enabled: boolean; min_value: number }; onSaved: () => void }) {
  const [enabled, setEnabled] = useState(cfg.enabled);
  const [min, setMin] = useState(String(cfg.min_value));
  return (
    <span
      style={{ display: "inline-flex", gap: 4, alignItems: "center" }}
      data-tip="Alert (on-screen + browser notification) when an insider makes an open-market purchase at or above this value in a stock you hold (PORT or paper)"
    >
      <label><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> alert on insider buys ≥ $</label>
      <input className="inp" style={{ width: 80 }} value={min} onChange={(e) => setMin(e.target.value)} />
      <button className="btn sm" onClick={async () => { await put("/api/insd/alert", { enabled, min_value: Number(min) || 0 }); onSaved(); }}>SAVE</button>
    </span>
  );
}
