import { useEffect, useMemo, useState } from "react";
import { api, put } from "../core/api";
import { useApi } from "../core/hooks";
import { cls, fmtBig, fmtInt, fmtPct, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface Fund {
  cik: number;
  name: string;
}
interface Row {
  cusip: string;
  put_call: string | null;
  issuer: string;
  cls: string;
  share_type: string;
  value: number;
  shares: number;
  prev_shares: number | null;
  prev_value: number | null;
  change: string | null;
  share_change: number | null;
  share_change_pct: number | null;
  ticker: string | null;
  ticker_status: string;
  pct: number | null;
  discretion: string | null;
  lines: number;
}
interface FundResp {
  cik: number;
  name: string;
  period: string;
  periods: string[];
  prev_period: string | null;
  prev_error: string | null;
  notice: string | null;
  filed: string;
  lag_days: number;
  filings_applied: { accession: string; form: string; filed: string; type: string }[];
  units: string;
  total_value: number;
  positions: number;
  counts: Record<string, number>;
  rows: Row[];
  mapping: { queued: number; error: string | null; keyed: boolean; eta_min: number };
  meta: Meta;
  notes: string[];
}

const CHANGE_CLS: Record<string, string> = { NEW: "up", ADDED: "up", REDUCED: "down", "SOLD OUT": "down", UNCHANGED: "muted" };
const FILTERS = ["ALL", "NEW", "ADDED", "REDUCED", "SOLD OUT", "UNCHANGED"] as const;

export default function INST({ ticker, panel }: FnProps) {
  const [mode, setMode] = useState<"funds" | "holders">(ticker ? "holders" : "funds");
  useEffect(() => setMode(ticker ? "holders" : "funds"), [ticker]);
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <button className={`btn sm ${mode === "funds" ? "on" : ""}`} onClick={() => setMode("funds")}>FUNDS</button>
        {ticker && <button className={`btn sm ${mode === "holders" ? "on" : ""}`} onClick={() => setMode("holders")}>WHO HOLDS {ticker}</button>}
        <span className="muted">SEC Form 13F · quarter-end snapshots filed up to 45 days later</span>
      </div>
      <div style={{ flex: 1, minHeight: 0 }}>{mode === "holders" && ticker ? <Holders ticker={ticker} panel={panel} /> : <Funds panel={panel} />}</div>
    </div>
  );
}

function Funds({ panel }: { panel: number }) {
  const tracked = useApi<{ funds: Fund[]; shortlist: Fund[] }>("/api/inst/tracked");
  const [cik, setCik] = useState<number | null>(() => {
    try {
      return Number(localStorage.getItem("atlas.inst.cik")) || null;
    } catch {
      return null;
    }
  });
  const [period, setPeriod] = useState<string | null>(null);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("ALL");
  const [q, setQ] = useState("");
  const [results, setResults] = useState<{ cik: number; name: string }[] | null>(null);
  const funds = tracked.data?.funds || [];
  const cur = cik ?? funds[0]?.cik ?? null;
  useEffect(() => {
    try {
      if (cur) localStorage.setItem("atlas.inst.cik", String(cur));
    } catch {
      /* ignore */
    }
  }, [cur]);
  const fund = useApi<FundResp>(cur ? `/api/inst/fund/${cur}${period ? `?period=${period}` : ""}` : null);
  // poll while ticker mapping is still running
  const pending = !!fund.data && fund.data.rows.some((r) => r.ticker_status === "mapping pending");
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(() => fund.reload(), 15000);
    return () => clearInterval(t);
  }, [pending, fund]);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);

  const saveTracked = async (list: Fund[]) => {
    await put("/api/inst/tracked", { funds: list });
    tracked.reload();
  };
  const rows = useMemo(() => (fund.data ? fund.data.rows.filter((r) => filter === "ALL" || r.change === filter) : []), [fund.data, filter]);
  const tip = () => (fund.data ? metaTip(fund.data.meta) : "");
  const cols: Col<Row>[] = [
    { key: "ticker", label: "Ticker", kind: "text", width: 70, get: (r) => r.ticker, render: (r) => (r.ticker ? <span className="label">{r.ticker}</span> : <span className="na" data-tip={`ticker N/A — ${r.ticker_status}\nCUSIP ${r.cusip}`}>N/A</span>) },
    { key: "issuer", label: "Issuer (as filed)", kind: "text", width: 210 },
    { key: "put_call", label: "Put/Call", kind: "text", width: 64 },
    { key: "cusip", label: "CUSIP", kind: "text", width: 92 },
    { key: "value", label: "Value $", kind: "big", width: 90, tip },
    { key: "pct", label: "% port", kind: "num", width: 66 },
    { key: "shares", label: "Shares", kind: "int", width: 110 },
    { key: "change", label: "QoQ", kind: "text", width: 86, render: (r) => (r.change ? <span className={CHANGE_CLS[r.change] || ""}>{r.change}</span> : <span className="na">N/A</span>) },
    { key: "share_change", label: "Share chg", kind: "int", width: 110, color: true },
    { key: "share_change_pct", label: "Chg %", kind: "pct", width: 76, color: true },
    { key: "prev_shares", label: "Prev shares", kind: "int", width: 110 },
    { key: "cls", label: "Class", kind: "text", width: 90 },
  ];
  const d = fund.data;
  return (
    <div style={{ display: "flex", height: "100%" }}>
      <div style={{ width: 230, borderRight: "1px solid var(--line)", overflow: "auto", flex: "none" }} className="pad">
        <div className="section-h">TRACKED FUNDS</div>
        {funds.map((f) => (
          <div key={f.cik} className={`suggest-row ${f.cik === cur ? "sel" : ""}`} onClick={() => { setCik(f.cik); setPeriod(null); }} data-tip={`CIK ${f.cik}`}>
            <span className="d" style={{ flex: 1 }}>{f.name}</span>
            <span className="muted" style={{ cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); saveTracked(funds.filter((x) => x.cik !== f.cik)); }} data-tip="Stop tracking">×</span>
          </div>
        ))}
        <div className="section-h">ADD A FILER</div>
        <input
          className="inp"
          style={{ width: "100%" }}
          placeholder="search EDGAR by name ⏎"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={async (e) => {
            if (e.key === "Enter" && q.trim().length >= 2) {
              try {
                setResults((await api<{ results: { cik: number; name: string }[] }>(`/api/inst/search?q=${encodeURIComponent(q.trim())}`)).results);
              } catch {
                setResults([]);
              }
            }
          }}
        />
        {results?.map((r) => (
          <div key={r.cik} className="suggest-row" onClick={() => { saveTracked([...funds, { cik: r.cik, name: r.name }]); setCik(r.cik); setResults(null); setQ(""); }} data-tip={`CIK ${r.cik} — click to track (works only if it files 13F-HR)`}>
            <span className="d">{r.name}</span>
          </div>
        ))}
        {results && !results.length && <div className="muted">No matches</div>}
        <button className="btn sm" style={{ marginTop: 6 }} onClick={() => tracked.data && saveTracked(tracked.data.shortlist)} data-tip="Restore the built-in list">RESET LIST</button>
      </div>
      <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
        {fund.loading && !d && <Loading what="13F filing (large funds can take ~20 s the first time)" />}
        {fund.error && !d && <ErrorBox error={fund.error} what="13F holdings" />}
        {d && (
          <>
            <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
              <div style={{ display: "flex", gap: 12, alignItems: "baseline", flexWrap: "wrap" }}>
                <span className="label" style={{ fontWeight: 700 }}>{d.name}</span>
                <span className="muted">CIK {d.cik}</span>
                <span>quarter ending</span>
                <select className="inp" value={d.period} onChange={(e) => setPeriod(e.target.value)}>
                  {d.periods.map((p) => <option key={p}>{p}</option>)}
                </select>
                <span data-tip={`13F reports are due 45 days after quarter end.\n${d.filings_applied.map((f) => `${f.form} ${f.accession} filed ${f.filed} (${f.type})`).join("\n")}`}>
                  filed <b className="label">{d.filed}</b> <span className="muted">({d.lag_days} days after quarter end)</span>
                </span>
                <Fresh meta={d.meta} />
              </div>
              {d.notice && <div className="warn" style={{ marginTop: 3 }}>⚠ {d.notice}</div>}
              <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 3 }}>
                <span data-tip={`Sum of reported values (${d.units})`}>Value <b className="label">${fmtBig(d.total_value)}</b></span>
                <span>Positions <b className="label">{fmtInt(d.positions)}</b></span>
                <span className="muted">vs {d.prev_period ?? "N/A"}{d.prev_error ? ` (prev N/A: ${d.prev_error})` : ""}:</span>
                {Object.entries(d.counts).map(([k, n]) => <span key={k} className={CHANGE_CLS[k]}>{k} {n}</span>)}
                {d.mapping.queued > 0 && (
                  <span className="muted" data-tip={`OpenFIGI ${d.mapping.keyed ? "with key (250 req/min)" : "without key (25 req/min, 10 per request) — add OPENFIGI_API_KEY to speed this up"}${d.mapping.error ? `\nLast error: ${d.mapping.error}` : ""}`}>
                    mapping tickers… {d.mapping.queued} left (~{d.mapping.eta_min} min)
                  </span>
                )}
              </div>
            </div>
            <div style={{ flex: 1, minHeight: 0 }}>
              <DataTable
                rows={rows}
                cols={cols}
                rowKey={(r) => `${r.cusip}-${r.put_call}`}
                filename={`13F-${d.cik}-${d.period}`}
                initialSort={{ key: "value", dir: -1 }}
                onSelect={(r) => r?.ticker && setTicker(panel, r.ticker)}
                onActivate={(r) => r.ticker && run(panel, `${r.ticker} DES`)}
                toolbar={
                  <div className="toolbar">
                    {FILTERS.map((f) => <button key={f} className={`btn sm ${filter === f ? "on" : ""}`} onClick={() => setFilter(f)}>{f}{f !== "ALL" ? ` ${d.counts[f] ?? 0}` : ""}</button>)}
                  </div>
                }
                footer={<span className="muted" data-tip={d.notes.join("\n")}>ⓘ what 13F does and doesn't show · Enter: DES</span>}
              />
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function Holders({ ticker, panel }: { ticker: string; panel: number }) {
  const r = useApi<{ rows: any[]; company: string | null; errors: Record<string, string>; funds_checked: number; note: string }>(`/api/inst/holders/${encodeURIComponent(ticker)}`);
  const run = useStore((s) => s.run);
  if (r.loading && !r.data) return <Loading what={`tracked funds' 13Fs for ${ticker} (first time can take a while)`} />;
  if (r.error && !r.data) return <ErrorBox error={r.error} what={`13F holders of ${ticker}`} />;
  if (!r.data) return null;
  const cols: Col<any>[] = [
    { key: "fund", label: "Fund", kind: "text", width: 230, render: (x) => <span className="label">{x.fund}</span> },
    { key: "period", label: "Quarter", kind: "text", width: 90 },
    { key: "filed", label: "Filed", kind: "text", width: 90 },
    { key: "put_call", label: "Put/Call", kind: "text", width: 64 },
    { key: "value", label: "Value $", kind: "big", width: 90 },
    { key: "pct", label: "% of fund", kind: "num", width: 76 },
    { key: "shares", label: "Shares", kind: "int", width: 110 },
    { key: "change", label: "QoQ", kind: "text", width: 86, render: (x) => <span className={CHANGE_CLS[x.change] || ""}>{x.change ?? "N/A"}</span> },
    { key: "share_change", label: "Share chg", kind: "int", width: 110, color: true },
    { key: "share_change_pct", label: "Chg %", kind: "pct", width: 76, color: true, render: (x) => (x.share_change_pct == null ? <span className="na">N/A</span> : <span className={cls(x.share_change_pct)}>{fmtPct(x.share_change_pct)}</span>) },
    { key: "match", label: "Matched by", kind: "text", width: 100 },
  ];
  return (
    <DataTable
      rows={r.data.rows}
      cols={cols}
      rowKey={(x, i) => `${x.cik}-${x.put_call}-${i}`}
      filename={`13F-holders-${ticker}`}
      initialSort={{ key: "value", dir: -1 }}
      onActivate={() => run(panel, "INST")}
      emptyText={`None of your ${r.data.funds_checked} tracked funds reported ${ticker} in their latest 13F`}
      toolbar={
        <div className="toolbar">
          <span className="label">{ticker}</span> <span className="muted">{r.data.company}</span>
          <span className="muted" data-tip={r.data.note}>· {r.data.funds_checked} tracked funds checked ⓘ</span>
          {Object.keys(r.data.errors).length > 0 && <span className="na" data-tip={Object.entries(r.data.errors).map(([k, v]) => `${k}: ${v}`).join("\n")}>· {Object.keys(r.data.errors).length} N/A</span>}
        </div>
      }
    />
  );
}
