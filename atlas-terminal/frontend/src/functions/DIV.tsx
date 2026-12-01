import { useApi } from "../core/hooks";
import { fmt, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { MV } from "../components/Val";
import type { FnProps } from ".";

interface Resp {
  history: { rows: { date: string; amount: number }[]; meta: Meta } | null;
  history_error?: string;
  annual: { year: number; total: number; count: number; complete: boolean }[];
  growth: Record<string, number | null>;
  growth_note?: string;
  frequency: number | null;
  metrics: { meta: Meta; payout_ratio: number | null; yield_ttm: number | null; yield_indicated: number | null; dps_ttm: number | null; dps_indicated: number | null; growth_5y_finnhub: number | null } | { error: string };
}

const FREQ: Record<number, string> = { 1: "Annual", 2: "Semi-annual", 4: "Quarterly", 12: "Monthly" };

export default function DIV({ ticker }: FnProps) {
  const { data, error, loading } = useApi<Resp>(ticker ? `/api/div/${encodeURIComponent(ticker)}` : null);
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} dividends`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} dividends`} />;
  if (!data) return null;
  const m = "meta" in data.metrics ? data.metrics : null;
  const hm = data.history?.meta;
  const max = Math.max(...data.annual.slice(0, 15).map((a) => a.total), 0);
  const growthMeta: Meta | undefined = hm ? { ...hm, note: data.growth_note } : undefined;

  const top = (
    <div className="pad">
      <div className="grid-2">
        <div>
          <div className="section-h">CURRENT</div>
          <div className="kv">
            <K l="Yield (TTM)"><MV v={m?.yield_ttm} meta={m?.meta} kind="pctu" na={"error" in data.metrics ? data.metrics.error : "not reported"} /></K>
            <K l="Yield (indicated)"><MV v={m?.yield_indicated} meta={m?.meta} kind="pctu" /></K>
            <K l="Dividend/share (TTM)"><MV v={m?.dps_ttm} meta={m?.meta} kind="price" /></K>
            <K l="Indicated annual"><MV v={m?.dps_indicated} meta={m?.meta} kind="price" /></K>
            <K l="Payout ratio (TTM)"><MV v={m?.payout_ratio} meta={m?.meta} kind="pctu" /></K>
            <K l="Frequency (last full yr)">
              <span data-tip={hm ? metaTip(hm) : undefined}>{data.frequency ? `${FREQ[data.frequency] || `${data.frequency}×/yr`}` : <span className="na">N/A</span>}</span>
            </K>
          </div>
        </div>
        <div>
          <div className="section-h">GROWTH (CAGR)</div>
          <div className="kv">
            {(["1y", "3y", "5y", "10y"] as const).map((k) => (
              <K key={k} l={`${k.toUpperCase()} dividend growth`}>
                <MV v={data.growth[k]} meta={growthMeta} kind="pct" color na="not enough complete years of history" />
              </K>
            ))}
            <K l="5Y growth (Finnhub)"><MV v={m?.growth_5y_finnhub} meta={m?.meta} kind="pct" color /></K>
          </div>
        </div>
      </div>
      {data.annual.length > 0 && (
        <>
          <div className="section-h">ANNUAL DIVIDENDS PER SHARE</div>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 3, height: 80, padding: "4px 0" }}>
            {[...data.annual.slice(0, 15)].reverse().map((a) => (
              <div key={a.year} style={{ flex: 1, textAlign: "center" }} data-tip={`${a.year}: ${fmt(a.total, 4)} (${a.count} payments)${a.complete ? "" : "\nYear in progress"}`}>
                <div style={{ height: max ? (a.total / max) * 60 : 0, background: a.complete ? "var(--amber-dim)" : "var(--line-2)" }} />
                <div className="muted" style={{ fontSize: 10 }}>{String(a.year).slice(2)}</div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );

  if (!data.history) {
    return (
      <div>
        {top}
        <div className="na pad">Dividend history N/A — {data.history_error}</div>
      </div>
    );
  }
  const rows = data.history.rows;
  const cols: Col<{ date: string; amount: number }>[] = [
    { key: "date", label: "Ex-date", kind: "text", width: 110 },
    { key: "amount", label: "Amount", kind: "num", width: 110, render: (r) => <span data-tip={metaTip(data.history!.meta)}>{fmt(r.amount, 4)}</span> },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ flex: "none", maxHeight: "60%", overflow: "auto" }}>{top}</div>
      <div style={{ flex: 1, minHeight: 0 }}>
        <DataTable rows={rows} cols={cols} rowKey={(r) => r.date} filename={`${ticker}-dividends`} footer={<span className="muted">{data.history.meta.source} · split-adjusted</span>} emptyText="No dividends" />
      </div>
    </div>
  );
}

function K({ l, children }: { l: string; children: React.ReactNode }) {
  return (
    <>
      <span className="k">{l}</span>
      <span className="v">{children}</span>
    </>
  );
}
