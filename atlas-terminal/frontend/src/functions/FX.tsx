import { useState } from "react";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtPct, metaTip } from "../core/format";
import type { Meta, QuoteEntry } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import { useStore } from "../core/store";
import type { FnProps } from ".";

interface Resp {
  currencies: string[];
  matrix: { base: string; cells: { rate: number; chg_pct: number | null }[] }[];
  date: string;
  prev_date: string | null;
  meta: Meta;
  note: string;
  live: Record<string, QuoteEntry>;
}

function dec(v: number) {
  return v >= 100 ? 2 : v >= 10 ? 3 : 4;
}

export default function FX({ panel }: FnProps) {
  const { data, error, loading } = useApi<Resp>("/api/fx", 30 * 60 * 1000);
  const [mode, setMode] = useState<"rate" | "chg">("rate");
  const liveSyms = data ? Object.keys(data.live) : [];
  const live = useLiveQuotes(liveSyms);
  const run = useStore((s) => s.run);
  if (loading && !data) return <Loading what="FX rates" />;
  if (error && !data) return <ErrorBox error={error} what="FX rates" />;
  if (!data) return null;
  return (
    <div className="pad">
      <div className="section-h">LIVE MAJORS (Yahoo spot)</div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "2px 18px", marginBottom: 6 }}>
        {liveSyms.map((s) => {
          const q = live[s]?.data ? live[s] : data.live[s];
          return (
            <span key={s} style={{ cursor: "pointer" }} onClick={() => run(panel, `${s} CH 1D`)} data-tip={q?.meta ? metaTip(q.meta) : `N/A — ${q?.error?.reason || "no data"}`}>
              <span className="label">{s.replace("=X", "").replace(/(...)(...)/, "$1/$2")}</span>{" "}
              {q?.data ? (
                <>
                  {fmt(q.data.last, dec(q.data.last ?? 1))} <span className={cls(q.data.change_pct)}>{fmtPct(q.data.change_pct)}</span>
                </>
              ) : (
                <span className="na">N/A</span>
              )}
            </span>
          );
        })}
      </div>
      <div className="toolbar" style={{ position: "static", padding: "3px 0" }}>
        <span className="label">CROSS-RATE MATRIX</span>
        <button className={`btn sm ${mode === "rate" ? "on" : ""}`} onClick={() => setMode("rate")}>RATES</button>
        <button className={`btn sm ${mode === "chg" ? "on" : ""}`} onClick={() => setMode("chg")}>1D % CHG</button>
        <span className="muted" data-tip={metaTip(data.meta)}>
          {data.meta.source} reference rates for {data.date} {data.prev_date ? `(chg vs ${data.prev_date})` : ""} <Fresh meta={data.meta} />
        </span>
      </div>
      <div style={{ overflow: "auto" }}>
        <table style={{ borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <td className="muted" data-tip="Row = 1 unit of base currency; column = quote currency">BASE \ QUOTE</td>
              {data.currencies.map((c) => (
                <td key={c} className="num label">{c}</td>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.matrix.map((row) => (
              <tr key={row.base}>
                <td className="label">{row.base}</td>
                {row.cells.map((c, i) => {
                  const q = data.currencies[i];
                  const diag = q === row.base;
                  const tip = `1 ${row.base} = ${fmt(c.rate, 6)} ${q}\n1D change ${c.chg_pct == null ? "N/A" : fmtPct(c.chg_pct, 3)}\n${data.note}\n${metaTip(data.meta)}`;
                  return (
                    <td key={q} className={`num ${diag ? "muted" : mode === "chg" ? cls(c.chg_pct) : ""}`} style={{ background: diag ? "var(--bg-2)" : undefined }} data-tip={diag ? undefined : tip}>
                      {diag ? "—" : mode === "rate" ? fmt(c.rate, dec(c.rate)) : c.chg_pct == null ? "N/A" : fmtPct(c.chg_pct, 2)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
