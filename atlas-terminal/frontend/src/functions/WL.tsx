import { useEffect, useMemo, useState } from "react";
import { api, del, patch, post } from "../core/api";
import { useApi, useLiveQuotes, useSymbols } from "../core/hooks";
import { searchSymbols } from "../core/fuzzy";
import { cls, fmtTime, freshLabel, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta, Quote, QuoteEntry } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { formatKind, type Kind } from "../components/Val";
import type { FnProps } from ".";

interface WLRow {
  id: number;
  name: string;
  columns: string[];
  symbols: string[];
}

interface ColDef {
  key: string;
  label: string;
  kind: Kind;
  ext?: boolean;
  color?: boolean;
  width?: number;
}

const ALL_COLS: ColDef[] = [
  { key: "name", label: "Name", kind: "text", width: 170 },
  { key: "last", label: "Last", kind: "price" },
  { key: "change", label: "Chg", kind: "chg", color: true, width: 80 },
  { key: "change_pct", label: "Chg %", kind: "pct", color: true, width: 80 },
  { key: "open", label: "Open", kind: "price" },
  { key: "high", label: "High", kind: "price" },
  { key: "low", label: "Low", kind: "price" },
  { key: "prev_close", label: "Prev Close", kind: "price" },
  { key: "volume", label: "Volume", kind: "int", ext: true, width: 110 },
  { key: "avg_volume_3m", label: "Avg Vol 3M", kind: "int", ext: true, width: 110 },
  { key: "bid", label: "Bid", kind: "price", ext: true },
  { key: "ask", label: "Ask", kind: "price", ext: true },
  { key: "high_52w", label: "52W High", kind: "price", ext: true },
  { key: "low_52w", label: "52W Low", kind: "price", ext: true },
  { key: "market_cap", label: "Mkt Cap", kind: "big", ext: true },
  { key: "time", label: "Time", kind: "text", width: 125 },
  { key: "source", label: "Source / Fresh", kind: "text", width: 160 },
];

interface Row {
  symbol: string;
  q?: QuoteEntry;
  ext?: { data: Quote; meta: Meta };
}

function cell(r: Row, key: string): { v: unknown; meta?: Meta; err?: string } {
  if (!r.q) return { v: null, err: "waiting for first quote" };
  if (r.q.error) return { v: null, err: r.q.error.reason };
  const d = r.q.data as Quote;
  if (key === "time") return { v: r.q.meta?.as_of ? fmtTime(r.q.meta.as_of) : null, meta: r.q.meta };
  if (key === "source") return { v: r.q.meta ? `${r.q.meta.source.replace(" (yfinance)", "")} ${freshLabel(r.q.meta.freshness, r.q.meta.delay_min)}` : null, meta: r.q.meta };
  if (d && d[key] !== undefined && d[key] !== null) return { v: d[key], meta: r.q.meta };
  if (key === "name" && r.ext?.data?.name) return { v: r.ext.data.name, meta: r.ext.meta };
  const def = ALL_COLS.find((c) => c.key === key);
  if (def?.ext && r.ext?.data && r.ext.data[key] !== undefined && r.ext.data[key] !== null) return { v: r.ext.data[key], meta: r.ext.meta };
  return { v: null, meta: r.q.meta, err: def?.ext ? "not reported by Yahoo for this symbol" : `not in ${r.q.meta?.source ?? "quote"} data` };
}

export default function WL({ panel }: FnProps) {
  const { data, error, loading, reload } = useApi<{ watchlists: WLRow[] }>("/api/watchlists");
  const [activeId, setActiveId] = useState<number | null>(() => {
    try {
      return Number(localStorage.getItem(`atlas.wl.active.${panel}`)) || null;
    } catch {
      return null;
    }
  });
  const [add, setAdd] = useState("");
  const [showCols, setShowCols] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);
  const { rows: universe } = useSymbols();

  const lists = data?.watchlists || [];
  const wl = lists.find((w) => w.id === activeId) || lists[0];
  useEffect(() => {
    if (wl)
      try {
        localStorage.setItem(`atlas.wl.active.${panel}`, String(wl.id));
      } catch {
        /* ignore */
      }
  }, [wl, panel]);

  const symbols = wl?.symbols || [];
  const live = useLiveQuotes(symbols);
  const needExt = !!wl?.columns.some((c) => ALL_COLS.find((d) => d.key === c)?.ext || c === "name");
  const extKey = needExt && symbols.length ? `/api/quotes?ext=1&symbols=${symbols.map(encodeURIComponent).join(",")}` : null;
  const ext = useApi<{ quotes: Record<string, QuoteEntry> }>(extKey, 30000);

  const rows: Row[] = useMemo(
    () => symbols.map((s) => ({ symbol: s, q: live[s] || ext.data?.quotes[s], ext: ext.data?.quotes[s]?.ext as Row["ext"] })),
    [symbols, live, ext.data],
  );

  const cols: Col<Row>[] = useMemo(() => {
    const chosen = (wl?.columns || []).map((k) => ALL_COLS.find((c) => c.key === k)).filter(Boolean) as ColDef[];
    return [
      { key: "symbol", label: "Ticker", kind: "text", width: 80, get: (r) => r.symbol, render: (r) => <span className="label">{r.symbol}</span> },
      ...chosen.map(
        (c): Col<Row> => ({
          key: c.key,
          label: c.label,
          kind: c.kind,
          width: c.width,
          get: (r) => cell(r, c.key).v,
          render: (r, dec) => {
            const x = cell(r, c.key);
            if (x.v === null || x.v === undefined) return <span className="na" data-tip={`N/A — ${x.err}`}>N/A</span>;
            return (
              <span className={c.color ? cls(x.v) : ""} data-tip={metaTip(x.meta)}>
                {formatKind(x.v, c.kind, c.key === "last" && r.symbol.endsWith("=X") ? 4 : dec)}
              </span>
            );
          },
        }),
      ),
    ];
  }, [wl?.columns]);

  if (loading && !data) return <Loading what="watchlists" />;
  if (error && !data) return <ErrorBox error={error} what="watchlists" />;

  const addSymbols = async () => {
    const parts = add.toUpperCase().split(/[\s,]+/).filter(Boolean);
    if (!wl || !parts.length) return;
    const resolved = parts.map((p) => (universe.some((u) => u.s === p) ? p : searchSymbols(universe, p, 1)[0]?.s || p));
    try {
      await post(`/api/watchlists/${wl.id}/symbols`, { symbols: resolved });
      setAdd("");
      setMsg(null);
      reload();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const remove = async (s: string) => {
    if (!wl) return;
    await del(`/api/watchlists/${wl.id}/symbols/${encodeURIComponent(s)}`);
    reload();
  };
  const newList = async () => {
    const name = prompt("New watchlist name");
    if (!name) return;
    try {
      const r = await post<{ id: number }>("/api/watchlists", { name });
      setActiveId(r.id);
      reload();
    } catch (e: any) {
      setMsg(e.message);
    }
  };
  const renameList = async () => {
    if (!wl) return;
    const name = prompt("Rename watchlist", wl.name);
    if (!name) return;
    await patch(`/api/watchlists/${wl.id}`, { name });
    reload();
  };
  const deleteList = async () => {
    if (!wl || !confirm(`Delete watchlist “${wl.name}”?`)) return;
    await del(`/api/watchlists/${wl.id}`);
    setActiveId(null);
    reload();
  };
  const toggleCol = async (k: string) => {
    if (!wl) return;
    const next = wl.columns.includes(k) ? wl.columns.filter((c) => c !== k) : ALL_COLS.map((c) => c.key).filter((c) => c === k || wl.columns.includes(c));
    await patch(`/api/watchlists/${wl.id}`, { columns: next });
    reload();
  };

  const suggestions = add.trim().length >= 1 ? searchSymbols(universe, add.split(/[\s,]+/).pop() || "", 6) : [];

  return (
    <DataTable
      rows={rows}
      cols={cols}
      rowKey={(r) => r.symbol}
      filename={`watchlist-${wl?.name || "export"}`}
      onSelect={(r) => setSelected(r?.symbol ?? null)}
      onActivate={(r) => setTicker(panel, r.symbol)}
      onKey={(e, r) => {
        if ((e.key === "Delete" || e.key === "Backspace") && r) remove(r.symbol);
      }}
      emptyText="Empty watchlist — add tickers above"
      toolbar={
        <>
          <div className="toolbar">
            {lists.map((w) => (
              <button key={w.id} className={`btn sm ${w.id === wl?.id ? "on" : ""}`} onClick={() => setActiveId(w.id)}>
                {w.name} <span className="muted">{w.symbols.length}</span>
              </button>
            ))}
            <button className="btn sm" onClick={newList} data-tip="New watchlist">
              +
            </button>
            <span className="muted">|</span>
            <div style={{ position: "relative" }}>
              <input
                className="inp"
                style={{ width: 150 }}
                placeholder="Add ticker(s) ⏎"
                value={add}
                onChange={(e) => setAdd(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && addSymbols()}
              />
              {suggestions.length > 0 && (
                <div className="suggest" style={{ minWidth: 300 }}>
                  {suggestions.map((s) => (
                    <div
                      key={s.s}
                      className="suggest-row"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        const parts = add.split(/[\s,]+/);
                        parts[parts.length - 1] = s.s;
                        setAdd(parts.join(" ") + " ");
                      }}
                    >
                      <span className="k">{s.s}</span>
                      <span className="d">{s.n}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <button className="btn sm" onClick={() => setShowCols((v) => !v)}>
              COLUMNS
            </button>
            <button className="btn sm" onClick={renameList}>
              RENAME
            </button>
            <button className="btn sm" onClick={deleteList}>
              DELETE
            </button>
            {selected && (
              <>
                <span className="muted">|</span>
                <button className="btn sm" onClick={() => run(panel, `${selected} DES`)} data-tip="Open in this panel">
                  {selected} DES
                </button>
                <button className="btn sm" onClick={() => remove(selected)} data-tip="Remove (Del)">
                  REMOVE
                </button>
              </>
            )}
            {msg && <span className="down">{msg}</span>}
          </div>
          {showCols && wl && (
            <div className="toolbar">
              {ALL_COLS.map((c) => (
                <label key={c.key} style={{ display: "inline-flex", gap: 3, alignItems: "center", cursor: "pointer" }}>
                  <input type="checkbox" checked={wl.columns.includes(c.key)} onChange={() => toggleCol(c.key)} />
                  <span className="label">{c.label}</span>
                </label>
              ))}
            </div>
          )}
        </>
      }
      footer={<span className="muted">Enter/double-click: send ticker to linked panels · Del: remove</span>}
    />
  );
}

export async function addToDefaultWatchlist(symbol: string) {
  const r = await api<{ watchlists: WLRow[] }>("/api/watchlists");
  if (r.watchlists[0]) await post(`/api/watchlists/${r.watchlists[0].id}/symbols`, { symbols: [symbol] });
}
