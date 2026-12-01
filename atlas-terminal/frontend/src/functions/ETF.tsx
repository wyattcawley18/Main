import { useMemo, useState } from "react";
import { useApi } from "../core/hooks";
import { fmt, fmtBig, fmtInt, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { useStore } from "../core/store";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { Bars } from "../components/Spark";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface Holding {
  ticker: string | null;
  name: string | null;
  cusip: string | null;
  weight: number | null;
  shares: number | null;
  value_usd?: number | null;
  asset_cat: string;
  asset_label: string;
  sector: string | null;
  sector_src: string | null;
  country?: string | null;
  ticker_status: string;
}
interface Holdings {
  symbol: string;
  fund_name: string | null;
  as_of: string | null;
  filed: string | null;
  lag_days: number | null;
  accession: string | null;
  source_kind: "issuer file" | "N-PORT";
  net_assets: number | null;
  n_holdings: number;
  rows: Holding[];
  sectors: { name: string; weight: number }[];
  countries: { name: string; weight: number }[] | null;
  countries_na: string | null;
  sector_note: string;
  mapping: { queued: number; keyed: boolean; eta_min: number; pending_rows: number; error: string | null };
  meta: Meta;
}
interface FundHdr { symbol: string; fund_name: string | null; as_of: string | null; source_kind: string; n_holdings: number; meta: Meta; lag_days: number | null }
interface Common { key: string; ticker: string | null; name: string | null; weight_a: number; weight_b: number; overlap: number }
interface Overlap {
  a: FundHdr;
  b: FundHdr;
  common: Common[];
  n_common: number;
  n_a: number;
  n_b: number;
  overlap_pct: number;
  a_in_b_pct: number;
  b_in_a_pct: number;
  formula: string;
  warning: string | null;
}
interface ExpRow { ticker: string | null; name: string | null; sector: string | null; direct: number; via_funds: number; via: { fund: string; value: number }[]; total: number; pct: number | null }
interface Exposure {
  total: number;
  rows: ExpRow[];
  residual: { fund: string; value: number }[];
  sectors: { name: string; value: number; pct: number | null }[];
  funds: { symbol: string; as_of: string | null; source: string; lag_days: number | null }[];
  notes: Record<string, string>;
  unpriced: string[];
  formula: string;
  warning: string;
}

const pct = (v: number | null | undefined) => (v == null ? "N/A" : `${fmt(v)}%`);

function srcLine(h: { source_kind: string; as_of: string | null; filed?: string | null; lag_days: number | null; meta: Meta }) {
  return h.source_kind === "N-PORT" ? (
    <span className="warn" data-tip={metaTip(h.meta)}>
      SEC N-PORT · holdings as of {h.as_of}, filed {h.filed ?? "?"} ({h.lag_days ?? "?"} days later) — issuer files for this fund can't be downloaded automatically
    </span>
  ) : (
    <span className="muted" data-tip={metaTip(h.meta)}>Official issuer file · as of {h.as_of}</span>
  );
}

export default function ETF({ ticker, args, panel }: FnProps) {
  const other = args.find((a) => /^[A-Z.^-]{1,10}$/i.test(a))?.toUpperCase();
  const [mode, setMode] = useState<"auto" | "exposure">(ticker ? "auto" : "exposure");
  const [cmp, setCmp] = useState("");
  const run = useStore((s) => s.run);
  const view = mode === "exposure" || !ticker ? "exposure" : other ? "overlap" : "holdings";
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        {ticker && <button className={`btn sm ${view === "holdings" ? "on" : ""}`} onClick={() => { setMode("auto"); if (other) run(panel, `${ticker} ETF`); }}>{ticker} HOLDINGS</button>}
        <button className={`btn sm ${view === "exposure" ? "on" : ""}`} onClick={() => setMode("exposure")} data-tip="Your PORT positions looked through into each ETF's holdings">MY EXPOSURE</button>
        {ticker && (
          <>
            <span className="muted" style={{ marginLeft: 8 }}>overlap {ticker} vs</span>
            <input className="inp" style={{ width: 70 }} value={cmp} placeholder={other ?? "XLK"} onChange={(e) => setCmp(e.target.value.toUpperCase())}
              onKeyDown={(e) => { if (e.key === "Enter" && cmp) { setMode("auto"); run(panel, `${ticker} ETF ${cmp}`); } }} />
            <button className={`btn sm ${view === "overlap" ? "on" : ""}`} disabled={!cmp && !other} onClick={() => { setMode("auto"); run(panel, `${ticker} ETF ${cmp || other}`); }}>COMPARE</button>
          </>
        )}
      </div>
      <div style={{ flex: 1, minHeight: 0 }}>
        {view === "holdings" && ticker && <HoldingsView ticker={ticker} panel={panel} />}
        {view === "overlap" && ticker && other && <OverlapView a={ticker} b={other} panel={panel} />}
        {view === "exposure" && <ExposureView panel={panel} />}
      </div>
    </div>
  );
}

function HoldingsView({ ticker, panel }: { ticker: string; panel: number }) {
  const { data, error, loading } = useApi<Holdings>(`/api/etf/${encodeURIComponent(ticker)}`, 60000);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);
  const isNport = data?.source_kind === "N-PORT";
  const cols: Col<Holding>[] = useMemo(
    () => [
      { key: "ticker", label: "Ticker", kind: "text", width: 70, render: (r) => (r.ticker ? <span className="label">{r.ticker}</span> : <span className="na" data-tip={`ticker N/A — ${r.ticker_status}`}>N/A</span>), tip: (r) => `${r.ticker_status}${r.cusip ? ` · CUSIP ${r.cusip}` : ""}` },
      { key: "name", label: "Name", kind: "text", width: 220 },
      { key: "weight", label: "Weight %", kind: "num", width: 76, tip: () => "% of fund net assets, as reported" },
      { key: "shares", label: "Shares", kind: "int", width: 110 },
      ...(isNport ? [{ key: "value_usd", label: "Value $", kind: "big" as const, width: 84 }] : []),
      { key: "asset_label", label: "Asset", kind: "text", width: 90 },
      { key: "sector", label: "Sector", kind: "text", width: 150, render: (r) => (r.sector ? <span>{r.sector}</span> : <span className="na" data-tip="Not in the S&P 500 GICS map and not among the largest names looked up">Unclassified</span>), tip: (r) => r.sector_src ?? undefined },
      ...(isNport ? [{ key: "country", label: "Country", kind: "text" as const, width: 62 }] : []),
    ],
    [isNport],
  );
  if (loading && !data) return <Loading what={`${ticker} holdings (N-PORT funds take ~10 s the first time)`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} ETF holdings`} />;
  if (!data) return null;
  return (
    <div style={{ display: "flex", height: "100%", minHeight: 0 }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <DataTable
          rows={data.rows}
          cols={cols}
          rowKey={(r, i) => `${r.cusip ?? r.ticker ?? "x"}-${i}`}
          filename={`${data.symbol}-holdings-${data.as_of}`}
          initialSort={{ key: "weight", dir: -1 }}
          onSelect={(r) => r?.ticker && setTicker(panel, r.ticker)}
          onActivate={(r) => r.ticker && run(panel, `${r.ticker} DES`)}
          toolbar={
            <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "baseline" }}>
                <span className="label" style={{ fontWeight: 700 }}>{data.fund_name ?? data.symbol}</span>
                <span>{fmtInt(data.n_holdings)} holdings</span>
                {data.net_assets != null && <span data-tip="Net assets on the report date (N-PORT)">net assets ${fmtBig(data.net_assets)}</span>}
                <Fresh meta={data.meta} />
              </div>
              <div>{srcLine(data)}</div>
              {data.mapping.pending_rows > 0 && (
                <div className="muted" data-tip={`OpenFIGI ${data.mapping.keyed ? "with key" : "without key (25 req/min) — OPENFIGI_API_KEY speeds this up"}`}>
                  mapping tickers… {data.mapping.pending_rows} rows pending (~{data.mapping.eta_min} min for the whole queue)
                </div>
              )}
            </div>
          }
          footer={<span className="muted">Enter: DES · weights as reported by the source</span>}
        />
      </div>
      <div style={{ width: 300, borderLeft: "1px solid var(--line)", overflow: "auto" }} className="pad">
        <div className="section-h" data-tip={data.sector_note}>SECTORS ⓘ</div>
        <Bars rows={data.sectors.map((s) => ({ name: s.name, v: s.weight }))} fmtV={pct} />
        <div className="section-h" style={{ marginTop: 8 }}>COUNTRIES</div>
        {data.countries ? <Bars rows={data.countries.slice(0, 15).map((s) => ({ name: s.name, v: s.weight }))} fmtV={pct} /> : <div className="na" data-tip={data.countries_na ?? ""}>N/A — {data.countries_na}</div>}
      </div>
    </div>
  );
}

function OverlapView({ a, b, panel }: { a: string; b: string; panel: number }) {
  const { data, error, loading } = useApi<Overlap>(`/api/etf/overlap?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`, 60000);
  const setTicker = useStore((s) => s.setTicker);
  const cols: Col<Common>[] = useMemo(
    () => [
      { key: "ticker", label: "Ticker", kind: "text", width: 70, render: (r) => (r.ticker ? <span className="label">{r.ticker}</span> : <span className="na">N/A</span>) },
      { key: "name", label: "Name", kind: "text", width: 220 },
      { key: "weight_a", label: `${a} wt %`, kind: "num", width: 80 },
      { key: "weight_b", label: `${b} wt %`, kind: "num", width: 80 },
      { key: "overlap", label: "Overlap %", kind: "num", width: 80, tip: () => "computed: min(weight in A, weight in B)" },
    ],
    [a, b],
  );
  if (loading && !data) return <Loading what={`${a} vs ${b} overlap`} />;
  if (error && !data) return <ErrorBox error={error} what={`${a} vs ${b} overlap`} />;
  if (!data) return null;
  const hdr = (h: FundHdr) => (
    <div>
      <span className="label">{h.symbol}</span> <span className="muted">{h.fund_name}</span> · {fmtInt(h.n_holdings)} holdings ·{" "}
      <span className={h.source_kind === "N-PORT" ? "warn" : "muted"} data-tip={metaTip(h.meta)}>{h.source_kind} as of {h.as_of}{h.lag_days != null ? ` (filed ${h.lag_days} days later)` : ""}</span>
    </div>
  );
  return (
    <DataTable
      rows={data.common}
      cols={cols}
      rowKey={(r) => r.key}
      filename={`overlap-${a}-${b}`}
      initialSort={{ key: "overlap", dir: -1 }}
      onSelect={(r) => r?.ticker && setTicker(panel, r.ticker)}
      toolbar={
        <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
          {hdr(data.a)}
          {hdr(data.b)}
          <div style={{ display: "flex", gap: 18, marginTop: 4, flexWrap: "wrap" }} data-tip={`computed: ${data.formula}`}>
            <span>Weight overlap <b className="label" style={{ fontSize: 16 }}>{fmt(data.overlap_pct)}%</b></span>
            <span>Common holdings <b className="label">{data.n_common}</b> <span className="muted">({data.n_a} in {a}, {data.n_b} in {b})</span></span>
            <span>{a}'s weight also in {b}: <b>{fmt(data.a_in_b_pct)}%</b></span>
            <span>{b}'s weight also in {a}: <b>{fmt(data.b_in_a_pct)}%</b></span>
          </div>
          {data.warning && <div className="warn">⚠ {data.warning}</div>}
        </div>
      }
      emptyText="No common holdings"
    />
  );
}

function ExposureView({ panel }: { panel: number }) {
  const { data, error, loading } = useApi<Exposure>("/api/etf/exposure", 60000);
  const setTicker = useStore((s) => s.setTicker);
  const cols: Col<ExpRow>[] = useMemo(
    () => [
      { key: "ticker", label: "Ticker", kind: "text", width: 80, render: (r) => (r.ticker ? <span className="label">{r.ticker}</span> : <span className="na" data-tip="ticker N/A (CUSIP not mapped yet)">N/A</span>) },
      { key: "name", label: "Name", kind: "text", width: 200 },
      { key: "sector", label: "Sector", kind: "text", width: 150 },
      { key: "direct", label: "Direct $", kind: "big", width: 90 },
      { key: "via_funds", label: "Via ETFs $", kind: "big", width: 90, tip: (r) => (r.via.length ? `computed:\n${r.via.map((v) => `${v.fund}: $${fmt(v.value)}`).join("\n")}` : undefined) },
      { key: "total", label: "Total $", kind: "big", width: 90 },
      { key: "pct", label: "% of portfolio", kind: "num", width: 100 },
    ],
    [],
  );
  if (loading && !data) return <Loading what="look-through exposure" />;
  if (error && !data) return <ErrorBox error={error} what="look-through exposure" />;
  if (!data) return null;
  if (!data.rows.length) return <div className="empty">No priced PORT positions yet — add positions in PORT to see your look-through exposure.</div>;
  return (
    <div style={{ display: "flex", height: "100%", minHeight: 0 }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <DataTable
          rows={data.rows}
          cols={cols}
          rowKey={(r, i) => `${r.ticker ?? r.name}-${i}`}
          filename="look-through-exposure"
          initialSort={{ key: "total", dir: -1 }}
          onSelect={(r) => r?.ticker && setTicker(panel, r.ticker)}
          toolbar={
            <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
              <div data-tip={data.formula}>
                <span className="section-h">MY TRUE EXPOSURE (COMPUTED)</span> <span className="label">${fmt(data.total)}</span> <span className="muted">across PORT positions ⓘ</span>
              </div>
              <div className="muted">
                ETFs looked through: {data.funds.length ? data.funds.map((f) => `${f.symbol} (${f.source} as of ${f.as_of})`).join(", ") : "none in PORT"}
              </div>
              {Object.entries(data.notes).map(([k, v]) => <div key={k} className="warn">{k}: {v}</div>)}
              {data.residual.length > 0 && <div className="muted" data-tip="Cash, derivatives and holdings without a ticker or CUSIP inside your ETFs">Inside ETFs but not single stocks: {data.residual.map((r) => `${r.fund} $${fmt(r.value)}`).join(", ")}</div>}
              {data.unpriced.length > 0 && <div className="warn">Not priced (excluded): {data.unpriced.join(", ")}</div>}
              <div className="warn">{data.warning}</div>
            </div>
          }
        />
      </div>
      <div style={{ width: 300, borderLeft: "1px solid var(--line)", overflow: "auto" }} className="pad">
        <div className="section-h">SECTOR EXPOSURE</div>
        <Bars rows={data.sectors.map((s) => ({ name: s.name, v: s.pct ?? 0, tip: `$${fmt(s.value)}` }))} fmtV={pct} />
      </div>
    </div>
  );
}
