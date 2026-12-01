import { useState } from "react";
import { useApi } from "../core/hooks";
import { fmtTime, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface Row {
  symbol: string;
  name: string;
  last: number | null;
  change: number | null;
  change_pct: number | null;
  volume?: number | null;
  avg_volume_3m?: number | null;
  market_cap?: number | null;
  exchange?: string;
}
type Part = { data: Row[]; meta: Meta } | { error: { reason: string } };
interface Resp {
  source: string;
  gainers: Part;
  losers: Part;
  active: Part;
}

export default function MOV({ panel }: FnProps) {
  const [source, setSource] = useState<"yahoo" | "fmp">("yahoo");
  const [tab, setTab] = useState<"gainers" | "losers" | "active">("gainers");
  const [minPrice, setMinPrice] = useState(source === "fmp" ? 1 : 0);
  const { data, error, loading } = useApi<Resp>(`/api/mov?source=${source}`, 5 * 60 * 1000);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);

  const part = data?.[tab];
  const rows = part && "data" in part ? part.data.filter((r) => (r.last ?? 0) >= minPrice) : [];
  const meta = part && "meta" in part ? part.meta : null;
  const cols: Col<Row>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 70, render: (r) => <span className="label">{r.symbol}</span> },
    { key: "name", label: "Name", kind: "text", width: 210 },
    { key: "last", label: "Last", kind: "price", width: 80, tip: () => metaTip(meta) },
    { key: "change", label: "Chg", kind: "chg", width: 80, color: true, tip: () => metaTip(meta) },
    { key: "change_pct", label: "Chg %", kind: "pct", width: 80, color: true, tip: () => metaTip(meta) },
    ...(source === "yahoo"
      ? ([
          { key: "volume", label: "Volume", kind: "int", width: 110 },
          { key: "rel_vol", label: "Rel Vol", kind: "ratio", width: 70, get: (r: Row) => (r.volume && r.avg_volume_3m ? r.volume / r.avg_volume_3m : null), headTip: "Volume / 3-month average volume (computed)" },
          { key: "market_cap", label: "Mkt Cap", kind: "big", width: 90 },
        ] as Col<Row>[])
      : []),
    { key: "exchange", label: "Exchange", kind: "text", width: 100 },
  ];
  const toolbar = (
    <div className="toolbar">
      {(["gainers", "losers", "active"] as const).map((t) => (
        <button key={t} className={`btn sm ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>
          {t === "active" ? "MOST ACTIVE" : t.toUpperCase()}
        </button>
      ))}
      <span className="muted">|</span>
      <button className={`btn sm ${source === "yahoo" ? "on" : ""}`} onClick={() => setSource("yahoo")} data-tip="Yahoo predefined screens: liquid US large/mid caps">
        LARGE/MID (Yahoo)
      </button>
      <button className={`btn sm ${source === "fmp" ? "on" : ""}`} onClick={() => { setSource("fmp"); setMinPrice(1); }} data-tip="FMP movers: every US listing incl. penny stocks (refreshed every 15 min to save quota)">
        ALL US (FMP)
      </button>
      <span className="muted">min price $</span>
      <input className="inp" style={{ width: 50 }} type="number" min={0} value={minPrice} onChange={(e) => setMinPrice(Number(e.target.value) || 0)} />
      <span style={{ marginLeft: "auto" }} />
      {meta && (
        <span className="muted" data-tip={metaTip(meta)}>
          {meta.source} · {fmtTime(meta.as_of || meta.fetched_at)} <Fresh meta={meta} />
        </span>
      )}
    </div>
  );
  if (loading && !data) return (<>{toolbar}<Loading what="movers" /></>);
  if (error && !data) return (<>{toolbar}<ErrorBox error={error} what="market movers" /></>);
  return (
    <DataTable
      rows={rows}
      cols={cols}
      rowKey={(r) => r.symbol}
      filename={`movers-${tab}-${source}`}
      toolbar={toolbar}
      onSelect={(r) => r && setTicker(panel, r.symbol)}
      onActivate={(r) => run(panel, `${r.symbol} DES`)}
      emptyText={part && "error" in part ? `N/A — ${part.error.reason}` : "No rows"}
      initialSort={tab === "active" ? undefined : { key: "change_pct", dir: tab === "gainers" ? -1 : 1 }}
      footer={<span className="muted">Select: send to linked panels · Enter: DES</span>}
    />
  );
}
