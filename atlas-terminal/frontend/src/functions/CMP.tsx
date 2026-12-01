import { useEffect, useMemo, useState } from "react";
import { del, invalidate, put } from "../core/api";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtBig, fmtPct, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta, QuoteEntry } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Row {
  symbol: string;
  is_base: boolean;
  pending?: boolean;
  meta: Meta | null;
  error: string | null;
  values: Record<string, number | null>;
}
interface Resp {
  symbol: string;
  peer_source: string;
  pending: boolean;
  columns: { key: string; label: string; field: string }[];
  rows: Row[];
}

export default function CMP({ ticker, panel }: FnProps) {
  const path = ticker ? `/api/cmp/${encodeURIComponent(ticker)}` : null;
  const [poll, setPoll] = useState(true);
  const { data, error, loading, reload } = useApi<Resp>(path, poll ? 3000 : undefined);
  const [add, setAdd] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const setTicker = useStore((s) => s.setTicker);
  useEffect(() => {
    if (data && !data.pending) setPoll(false);
  }, [data]);
  const syms = useMemo(() => data?.rows.map((r) => r.symbol) || [], [data]);
  const live = useLiveQuotes(syms);

  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} peers`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} peer comparison`} />;
  if (!data) return null;

  const peers = data.rows.filter((r) => !r.is_base).map((r) => r.symbol);
  const savePeers = async (list: string[]) => {
    await put(`/api/cmp/${ticker}/peers`, { peers: list });
    invalidate(path!);
    setPoll(true);
    reload();
  };

  const q = (r: Row): QuoteEntry | undefined => live[r.symbol];
  const cols: Col<Row>[] = [
    { key: "symbol", label: "Ticker", kind: "text", width: 80, get: (r) => r.symbol, render: (r) => <span className={r.is_base ? "label" : ""} style={r.is_base ? { fontWeight: 700 } : undefined}>{r.is_base ? "▶ " : ""}{r.symbol}</span> },
    {
      key: "last", label: "Last", kind: "price", width: 84, get: (r) => q(r)?.data?.last ?? null,
      render: (r) => (q(r)?.data ? <span data-tip={metaTip(q(r)!.meta)}>{fmt(q(r)!.data!.last)}</span> : <span className="na" data-tip={q(r)?.error?.reason || "waiting for quote"}>N/A</span>),
    },
    {
      key: "chg", label: "Chg %", kind: "pct", width: 76, get: (r) => q(r)?.data?.change_pct ?? null,
      render: (r) => (q(r)?.data ? <span className={cls(q(r)!.data!.change_pct)} data-tip={metaTip(q(r)!.meta)}>{fmtPct(q(r)!.data!.change_pct)}</span> : <span className="na">N/A</span>),
    },
    ...data.columns.map(
      (c): Col<Row> => ({
        key: c.key,
        label: c.label,
        kind: "num",
        width: c.key === "market_cap" ? 92 : 86,
        headTip: `Finnhub basic financials field: ${c.field}`,
        get: (r) => r.values[c.key] ?? null,
        render: (r, dec) => {
          if (r.pending) return <span className="muted" data-tip="Fetching — Finnhub free tier allows 60 calls/min">…</span>;
          const v = r.values[c.key];
          if (v == null) return <span className="na" data-tip={`N/A — ${r.error || `Finnhub did not report ${c.field} for ${r.symbol}`}`}>N/A</span>;
          const growthLike = c.key.includes("growth") || c.key === "ret_52w";
          return (
            <span className={growthLike ? cls(v) : ""} data-tip={`${c.label}: ${c.field}\n${metaTip(r.meta)}`}>
              {c.key === "market_cap" ? fmtBig(v) : fmt(v, dec)}
            </span>
          );
        },
      }),
    ),
  ];

  return (
    <DataTable
      rows={data.rows}
      cols={cols}
      rowKey={(r) => r.symbol}
      filename={`${ticker}-peers`}
      onSelect={(r) => setSel(r?.symbol ?? null)}
      onActivate={(r) => setTicker(panel, r.symbol)}
      onKey={(e, r) => {
        if ((e.key === "Delete" || e.key === "Backspace") && r && !r.is_base) savePeers(peers.filter((p) => p !== r.symbol));
      }}
      rowClass={(r) => (r.is_base ? "sel" : undefined)}
      toolbar={
        <div className="toolbar">
          <span className="muted">Peers: {data.peer_source === "user" ? "your list" : `from ${data.peer_source}`}</span>
          <input
            className="inp"
            style={{ width: 120 }}
            placeholder="Add peer(s) ⏎"
            value={add}
            onChange={(e) => setAdd(e.target.value.toUpperCase())}
            onKeyDown={(e) => {
              if (e.key === "Enter" && add.trim()) {
                savePeers([...peers, ...add.split(/[\s,]+/).filter(Boolean)]);
                setAdd("");
              }
            }}
          />
          {sel && sel !== ticker && (
            <button className="btn sm" onClick={() => savePeers(peers.filter((p) => p !== sel))}>
              REMOVE {sel}
            </button>
          )}
          {data.peer_source === "user" && (
            <button
              className="btn sm"
              onClick={async () => {
                await del(`/api/cmp/${ticker}/peers`);
                invalidate(path!);
                setPoll(true);
                reload();
              }}
            >
              RESET PEERS
            </button>
          )}
          {data.pending && <span className="muted">fetching remaining peers (rate-limited)…</span>}
        </div>
      }
      footer={<span className="muted">Enter: load ticker in linked panels · Del: remove peer</span>}
    />
  );
}
