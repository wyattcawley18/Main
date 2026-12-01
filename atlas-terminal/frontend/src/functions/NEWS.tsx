import { useState } from "react";
import { useApi } from "../core/hooks";
import { fmtTime, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Item {
  id: number;
  time: string | null;
  headline: string;
  source: string;
  summary: string | null;
  url: string;
  related: string | null;
}
interface Resp {
  symbol: string | null;
  items: Item[];
  meta: Meta;
}

function ago(iso: string | null): string {
  if (!iso) return "";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 60) return `${m}m ago`;
  if (m < 48 * 60) return `${Math.round(m / 60)}h ago`;
  return `${Math.round(m / 1440)}d ago`;
}

export default function NEWS({ ticker, args }: FnProps) {
  const [market, setMarket] = useState(!ticker || args.includes("MKT"));
  const sym = market ? null : ticker;
  const { data, error, loading } = useApi<Resp>(sym ? `/api/news/${encodeURIComponent(sym)}` : "/api/news", 5 * 60 * 1000);
  const [sel, setSel] = useState<Item | null>(null);

  const toolbar = (
    <div className="toolbar">
      {ticker && (
        <button className={`btn sm ${!market ? "on" : ""}`} onClick={() => setMarket(false)}>
          {ticker} NEWS
        </button>
      )}
      <button className={`btn sm ${market ? "on" : ""}`} onClick={() => setMarket(true)}>
        TOP MARKET HEADLINES
      </button>
      <span style={{ marginLeft: "auto" }} />
      {data && (
        <span className="muted" data-tip={metaTip(data.meta)}>
          {data.meta.source} · refreshed {fmtTime(data.meta.fetched_at)} · {sym ? "last 14 days" : "latest"}
        </span>
      )}
    </div>
  );
  if (loading && !data) return (<>{toolbar}<Loading what="news" /></>);
  if (error && !data) return (<>{toolbar}<ErrorBox error={error} what="news" /></>);
  if (!data) return toolbar;

  const cols: Col<Item>[] = [
    { key: "time", label: "Time", kind: "text", width: 130, get: (r) => r.time, render: (r) => <span className="muted" data-tip={`${r.time ? new Date(r.time).toString() : "N/A"}\n${ago(r.time)}`}>{fmtTime(r.time, true)}</span> },
    { key: "source", label: "Source", kind: "text", width: 110, get: (r) => r.source },
    { key: "headline", label: "Headline", kind: "text", width: 900, get: (r) => r.headline, render: (r) => <span className="label" data-tip={r.summary ? r.summary.slice(0, 400) : "No summary provided"}>{r.headline}</span> },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ flex: 1, minHeight: 0 }}>
        <DataTable
          rows={data.items}
          cols={cols}
          rowKey={(r, i) => `${r.id}-${i}`}
          filename={`news-${sym || "market"}`}
          onSelect={setSel}
          onActivate={(r) => window.open(r.url, "_blank", "noopener")}
          initialSort={{ key: "time", dir: -1 }}
          emptyText={sym ? `No ${sym} news from ${data.meta.source} in the last 14 days` : "No headlines"}
          toolbar={toolbar}
          footer={<span className="muted">Enter/double-click opens the article in a new tab</span>}
        />
      </div>
      {sel && (
        <div className="pad" style={{ borderTop: "1px solid var(--line-2)", maxHeight: "35%", overflow: "auto", flex: "none" }}>
          <div className="label" style={{ fontWeight: 700 }}>{sel.headline}</div>
          <div className="muted">
            {sel.source} · {fmtTime(sel.time, true)} ({ago(sel.time)}){sel.related ? ` · ${sel.related}` : ""}
          </div>
          <div className="desc" style={{ marginTop: 4 }}>{sel.summary || "No summary provided by the source."}</div>
          <a href={sel.url} target="_blank" rel="noreferrer">Open article ↗</a>
        </div>
      )}
    </div>
  );
}
