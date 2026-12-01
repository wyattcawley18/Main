import { useMemo } from "react";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtBig, fmtPct, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

type Timing = "BMO" | "AMC" | "DMH" | null;
interface Report {
  date: string;
  when: string | null;
  timing: Timing;
  timing_src: string | null;
  eps_est: number | null;
  eps_actual: number | null;
  surprise_pct: number | null;
  surprise_computed?: boolean;
  rev_est: number | null;
  rev_actual: number | null;
  rev_surprise_pct: number | null;
  src: string[];
  move_pct?: number | null;
  before_date?: string;
  after_date?: string;
  before_close?: number;
  after_close?: number;
  why?: string;
}
interface Quote { strike: number; bid: number | null; ask: number | null; last: number | null; last_trade: string | null; contract: string }
interface Implied {
  pct: number | null;
  why?: string;
  strike?: number;
  call_mid?: number;
  put_mid?: number;
  call?: Quote;
  put?: Quote;
  expiry?: string;
  reaction_day?: string;
  days_after_reaction?: number;
  warning?: string | null;
  spot?: number;
  spot_meta?: Meta;
  chain_meta?: Meta;
  market_open?: boolean;
  formula?: string;
  last_trade?: string;
}
interface Resp {
  symbol: string;
  next: Report | null;
  next_timing_label: string | null;
  next_conflict: string | null;
  reports: Report[];
  stats: { n: number; avg_abs: number | null; median_abs: number | null; up: number; down: number };
  implied: Implied;
  metas: Record<string, Meta>;
  errors: Record<string, string>;
  price_source: string;
  notes: string[];
}

const TL: Record<string, string> = { BMO: "Before open", AMC: "After close", DMH: "During hours" };

function NA({ why }: { why?: string }) {
  return <span className="na" data-tip={why || "not available"}>N/A</span>;
}

export default function EARN({ ticker }: FnProps) {
  const { data, error, loading } = useApi<Resp>(ticker ? `/api/earn/${encodeURIComponent(ticker)}` : null, 120000);
  const cols: Col<Report>[] = useMemo(
    () => [
      { key: "date", label: "Report date", kind: "text", width: 92 },
      { key: "timing", label: "Time", kind: "text", width: 92, render: (r) => (r.timing ? <span>{TL[r.timing]}</span> : <NA why="Announcement time not published by the sources" />), tip: (r) => (r.when ? `${r.when} (US/Eastern) · ${r.timing_src}` : undefined) },
      { key: "eps_est", label: "EPS est", kind: "num", width: 70 },
      { key: "eps_actual", label: "EPS actual", kind: "num", width: 78 },
      { key: "surprise_pct", label: "EPS surp %", kind: "pct", width: 82, color: true, tip: (r) => (r.surprise_computed ? "computed: (actual − estimate) ÷ |estimate|" : `as reported by ${r.src.join(" / ")}`) },
      { key: "rev_est", label: "Rev est", kind: "big", width: 78, render: (r) => (r.rev_est == null ? <NA why="Revenue estimates exist on the free plans only for the most recent reports" /> : <span>{fmtBig(r.rev_est)}</span>) },
      { key: "rev_actual", label: "Rev actual", kind: "big", width: 82, render: (r) => (r.rev_actual == null ? <NA why="Revenue actuals exist on the free plans only for the most recent reports (FMP: 5)" /> : <span>{fmtBig(r.rev_actual)}</span>) },
      { key: "rev_surprise_pct", label: "Rev surp %", kind: "pct", width: 80, color: true, tip: () => "computed: actual ÷ estimate − 1" },
      {
        key: "move_pct",
        label: "Price move",
        kind: "pct",
        width: 150,
        render: (r) =>
          r.move_pct == null ? (
            <NA why={r.why} />
          ) : (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
              <span className={cls(r.move_pct)} style={{ width: 54, textAlign: "right" }}>{fmtPct(r.move_pct)}</span>
              <span style={{ display: "inline-block", height: 8, width: Math.min(80, Math.abs(r.move_pct) * 4), background: r.move_pct >= 0 ? "var(--up)" : "var(--down)" }} />
            </span>
          ),
        tip: (r) => (r.move_pct == null ? r.why : `computed: close ${r.after_date} ${fmt(r.after_close)} ÷ close ${r.before_date} ${fmt(r.before_close)} − 1\n${r.timing === "AMC" ? "After-close report: report-day close → next trading day's close" : "Before-open / intraday report: previous close → report-day close"}`),
      },
      { key: "src", label: "Sources", kind: "text", width: 120, get: (r) => r.src.join(" / ") },
    ],
    [],
  );
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} earnings`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} earnings`} />;
  if (!data) return null;
  const n = data.next;
  const im = data.implied;
  const ym = data.metas.yahoo ?? data.metas.finnhub_calendar ?? data.metas.fmp;
  const imTip = im.pct != null && im.call && im.put
    ? `computed: ${im.formula}\nExpiration ${im.expiry} (reaction day ${im.reaction_day})\nStrike ${im.strike}\nCall ${im.call.contract}: bid ${fmt(im.call.bid)} / ask ${fmt(im.call.ask)} → mid ${fmt(im.call_mid)}\nPut ${im.put.contract}: bid ${fmt(im.put.bid)} / ask ${fmt(im.put.ask)} → mid ${fmt(im.put_mid)}\nSpot ${fmt(im.spot)} (${im.spot_meta?.source ?? "?"})\nNewest trade in these contracts: ${im.last_trade}\n${metaTip(im.chain_meta)}${im.market_open ? "" : "\nMarket closed: quotes are from the last session"}`
    : im.why;
  const toolbar = (
    <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
      <div style={{ display: "flex", gap: 18, flexWrap: "wrap", alignItems: "flex-start" }}>
        <div>
          <div className="section-h">NEXT REPORT</div>
          {n ? (
            <div className="kv">
              <span className="k">Date</span>
              <span className="v label" data-tip={`${n.when ?? n.date} · sources: ${n.src.join(" / ")}`}>{n.date}</span>
              <span className="k">Time</span>
              <span className="v">{n.timing ? <span data-tip={`per ${n.timing_src}`}>{data.next_timing_label}</span> : <NA why="Time not announced yet" />}</span>
              <span className="k">EPS consensus</span>
              <span className="v">{n.eps_est == null ? <NA why="No estimate from Yahoo, Finnhub or FMP" /> : <span data-tip={n.src.join(" / ")}>{fmt(n.eps_est)}</span>}</span>
              <span className="k">Revenue consensus</span>
              <span className="v">{n.rev_est == null ? <NA why="No revenue estimate on the free plans for this report" /> : <span data-tip={n.src.join(" / ")}>{fmtBig(n.rev_est)}</span>}</span>
            </div>
          ) : (
            <div className="na" data-tip="No upcoming report in any source">No upcoming report date</div>
          )}
          {data.next_conflict && <div className="warn" style={{ maxWidth: 380 }}>⚠ {data.next_conflict}</div>}
        </div>
        <div>
          <div className="section-h">IMPLIED MOVE (COMPUTED)</div>
          <div className="big-price" data-tip={imTip}>{im.pct == null ? <span className="na" style={{ fontSize: 14 }}>N/A — {im.why}</span> : `±${fmt(im.pct)}%`}</div>
          {im.pct != null && (
            <div className="muted" data-tip={imTip}>
              ATM {im.strike} straddle, exp {im.expiry} · mid {fmt((im.call_mid ?? 0) + (im.put_mid ?? 0))} on spot {fmt(im.spot)} <Fresh meta={im.chain_meta} />
            </div>
          )}
          {im.warning && <div className="warn" style={{ maxWidth: 380 }}>⚠ {im.warning}</div>}
        </div>
        <div>
          <div className="section-h">PAST REACTIONS (COMPUTED)</div>
          <div className="kv" data-tip={`computed over the last ${data.stats.n} reports with a known announcement time\nPrices: ${data.price_source}`}>
            <span className="k">Average |move|</span>
            <span className="v">{data.stats.avg_abs == null ? <NA why="no measurable reactions" /> : `${fmt(data.stats.avg_abs)}%`}</span>
            <span className="k">Median |move|</span>
            <span className="v">{data.stats.median_abs == null ? <NA why="no measurable reactions" /> : `${fmt(data.stats.median_abs)}%`}</span>
            <span className="k">Up / down</span>
            <span className="v"><span className="up">{data.stats.up}</span> / <span className="down">{data.stats.down}</span> <span className="muted">of {data.stats.n}</span></span>
          </div>
        </div>
        <div style={{ marginLeft: "auto", textAlign: "right" }}>
          {ym && <Fresh meta={ym} />}
          {Object.keys(data.errors).length > 0 && (
            <div className="muted" data-tip={Object.entries(data.errors).map(([k, v]) => `${k}: ${v}`).join("\n")}>some sources unavailable ⓘ</div>
          )}
        </div>
      </div>
    </div>
  );
  return (
    <DataTable
      rows={data.reports}
      cols={cols}
      rowKey={(r) => r.date}
      filename={`${data.symbol}-earnings`}
      toolbar={toolbar}
      emptyText="No past reports in the sources"
      footer={<span className="muted" data-tip={data.notes.join("\n\n")}>ⓘ how moves and the implied move are computed</span>}
    />
  );
}
