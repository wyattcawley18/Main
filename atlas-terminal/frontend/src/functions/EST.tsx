import { useApi } from "../core/hooks";
import { cls, fmt, fmtBig, fmtPct, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { MV } from "../components/Val";
import type { FnProps } from ".";

type Part<T> = { data: T; meta: Meta } | { error: { reason: string } };
interface Rec {
  period: string;
  strongBuy: number;
  buy: number;
  hold: number;
  sell: number;
  strongSell: number;
}
interface EstResp {
  recommendations: Part<Rec[]>;
  ratings_consensus: Part<{ strongBuy: number; buy: number; hold: number; sell: number; strongSell: number; consensus: string }>;
  price_target: Part<{ targetHigh: number; targetLow: number; targetConsensus: number; targetMedian: number; last: number | null; upside_pct: number | null }>;
  quote_meta: Meta | null;
  estimates: Part<Record<string, any>[]>;
  earnings: { rows: { date: string; eps_est: number | null; eps_actual: number | null; surprise: number | null; surprise_pct: number | null; rev_est: number | null; rev_actual: number | null; source: string }[]; meta: Meta[]; errors: string[] };
}

const ok = <T,>(p: Part<T>): p is { data: T; meta: Meta } => !!p && "data" in p && p.data != null;
const NA = ({ p }: { p: Part<unknown> }) => <div className="na pad" data-tip={"error" in p ? p.error.reason : ""}>N/A — {"error" in p ? p.error.reason : "not available"}</div>;

const REC_COLORS = ["#0fa958", "#22d36b", "#8a949e", "#ff8c69", "#ff4545"];

export default function EST({ ticker }: FnProps) {
  const { data, error, loading } = useApi<EstResp>(ticker ? `/api/est/${encodeURIComponent(ticker)}` : null);
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} estimates`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} estimates`} />;
  if (!data) return null;
  const pt = data.price_target;
  const recs = data.recommendations;
  const latest = ok(recs) ? recs.data[0] : ok(data.ratings_consensus) ? { period: "consensus", ...data.ratings_consensus.data } : null;
  const recMeta = ok(recs) ? recs.meta : ok(data.ratings_consensus) ? data.ratings_consensus.meta : null;
  const total = latest ? latest.strongBuy + latest.buy + latest.hold + latest.sell + latest.strongSell : 0;
  const est = ok(data.estimates) ? [...data.estimates.data].sort((a, b) => (a.date < b.date ? -1 : 1)) : [];
  const today = new Date().toISOString().slice(0, 10);

  return (
    <div className="pad">
      <div className="grid-2">
        <div>
          <div className="section-h">PRICE TARGET</div>
          {ok(pt) ? (
            <div className="kv">
              <span className="k">Consensus</span>
              <span className="v"><MV v={pt.data.targetConsensus} meta={pt.meta} kind="price" /></span>
              <span className="k">Median</span>
              <span className="v"><MV v={pt.data.targetMedian} meta={pt.meta} kind="price" /></span>
              <span className="k">High</span>
              <span className="v"><MV v={pt.data.targetHigh} meta={pt.meta} kind="price" /></span>
              <span className="k">Low</span>
              <span className="v"><MV v={pt.data.targetLow} meta={pt.meta} kind="price" /></span>
              <span className="k">Last price</span>
              <span className="v"><MV v={pt.data.last} meta={data.quote_meta} kind="price" na="quote unavailable" /></span>
              <span className="k">Upside to consensus</span>
              <span className="v">
                <MV v={pt.data.upside_pct} meta={pt.meta} kind="pct" color na="needs consensus target and last price" />
              </span>
            </div>
          ) : (
            <NA p={pt} />
          )}
        </div>
        <div>
          <div className="section-h">ANALYST RECOMMENDATIONS</div>
          {latest && recMeta ? (
            <>
              <div style={{ display: "flex", height: 14, margin: "4px 0", border: "1px solid var(--line-2)" }} data-tip={metaTip(recMeta)}>
                {(["strongBuy", "buy", "hold", "sell", "strongSell"] as const).map((k, i) =>
                  latest[k] ? <div key={k} style={{ width: `${(latest[k] / total) * 100}%`, background: REC_COLORS[i] }} /> : null,
                )}
              </div>
              <div className="kv">
                {(["strongBuy", "buy", "hold", "sell", "strongSell"] as const).map((k, i) => (
                  <Pair key={k} label={["Strong Buy", "Buy", "Hold", "Sell", "Strong Sell"][i]}>
                    <span style={{ color: REC_COLORS[i] }} data-tip={metaTip(recMeta)}>
                      {latest[k]} ({total ? ((latest[k] / total) * 100).toFixed(0) : 0}%)
                    </span>
                  </Pair>
                ))}
                {ok(data.ratings_consensus) && (
                  <Pair label="FMP consensus">
                    <span className="label" data-tip={metaTip(data.ratings_consensus.meta)}>{data.ratings_consensus.data.consensus}</span>
                  </Pair>
                )}
              </div>
              {ok(recs) && recs.data.length > 1 && (
                <table style={{ width: "100%", marginTop: 6, borderCollapse: "collapse" }} data-tip={metaTip(recs.meta)}>
                  <thead>
                    <tr className="label">
                      <td>Month</td>
                      <td className="num">SB</td>
                      <td className="num">B</td>
                      <td className="num">H</td>
                      <td className="num">S</td>
                      <td className="num">SS</td>
                    </tr>
                  </thead>
                  <tbody>
                    {recs.data.slice(0, 6).map((r) => (
                      <tr key={r.period}>
                        <td className="muted">{r.period.slice(0, 7)}</td>
                        <td className="num">{r.strongBuy}</td>
                        <td className="num">{r.buy}</td>
                        <td className="num">{r.hold}</td>
                        <td className="num">{r.sell}</td>
                        <td className="num">{r.strongSell}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </>
          ) : (
            <NA p={recs} />
          )}
        </div>
      </div>

      <div className="section-h">CONSENSUS ESTIMATES (ANNUAL)</div>
      {ok(data.estimates) ? (
        <table style={{ width: "100%", borderCollapse: "collapse" }} data-tip={metaTip(data.estimates.meta)}>
          <thead>
            <tr className="label">
              <td>Fiscal year end</td>
              <td className="num">Revenue avg</td>
              <td className="num">Rev low</td>
              <td className="num">Rev high</td>
              <td className="num">EPS avg</td>
              <td className="num">EPS low</td>
              <td className="num">EPS high</td>
              <td className="num"># Rev / EPS</td>
            </tr>
          </thead>
          <tbody>
            {est.map((r) => (
              <tr key={r.date} className={r.date < today ? "muted" : ""}>
                <td>{r.date}{r.date < today ? " (past)" : ""}</td>
                <td className="num">{fmtBig(r.revenueAvg)}</td>
                <td className="num">{fmtBig(r.revenueLow)}</td>
                <td className="num">{fmtBig(r.revenueHigh)}</td>
                <td className="num">{fmt(r.epsAvg)}</td>
                <td className="num">{fmt(r.epsLow)}</td>
                <td className="num">{fmt(r.epsHigh)}</td>
                <td className="num">{r.numAnalystsRevenue ?? "N/A"} / {r.numAnalystsEps ?? "N/A"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <NA p={data.estimates} />
      )}

      <div className="section-h">EARNINGS HISTORY & SURPRISES</div>
      {data.earnings.rows.length ? (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr className="label">
              <td>Date</td>
              <td className="num">EPS est</td>
              <td className="num">EPS actual</td>
              <td className="num">Surprise</td>
              <td className="num">Surprise %</td>
              <td className="num">Rev est</td>
              <td className="num">Rev actual</td>
              <td>Source</td>
            </tr>
          </thead>
          <tbody>
            {data.earnings.rows.map((r, i) => {
              const m = data.earnings.meta.find((x) => x.source === r.source);
              const tip = `${r.source === "Finnhub" ? "Date = fiscal period end" : "Date = report date"}\n${metaTip(m)}`;
              const upcoming = r.eps_actual == null && r.date >= today;
              return (
                <tr key={i} data-tip={tip}>
                  <td>{r.date}{upcoming ? " ▸ upcoming" : ""}</td>
                  <td className="num">{fmt(r.eps_est)}</td>
                  <td className="num">{upcoming ? <span className="muted">—</span> : fmt(r.eps_actual)}</td>
                  <td className={`num ${cls(r.surprise)}`}>{r.surprise == null ? "N/A" : fmt(r.surprise)}</td>
                  <td className={`num ${cls(r.surprise_pct)}`}>{r.surprise_pct == null ? "N/A" : fmtPct(r.surprise_pct)}</td>
                  <td className="num">{fmtBig(r.rev_est)}</td>
                  <td className="num">{fmtBig(r.rev_actual)}</td>
                  <td className="muted">{r.source}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <div className="na pad">N/A — {data.earnings.errors.join("; ") || "no earnings history"}</div>
      )}
      <div className="muted" style={{ marginTop: 6 }}>Free plans: Finnhub returns the last 4 quarters, FMP the last 5 reports (incl. the next scheduled one).</div>
    </div>
  );
}

function Pair({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <span className="k">{label}</span>
      <span className="v">{children}</span>
    </>
  );
}
