import { useState } from "react";
import { useApi } from "../core/hooks";
import { downloadCSV } from "../core/csv";
import { fmt } from "../core/format";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Resp {
  symbols: string[];
  matrix: (number | null)[][];
  observations: number;
  start: string | null;
  end: string | null;
  period: string;
  ann_vol_pct: Record<string, number | null>;
  errors: Record<string, string>;
  method: string;
}

function bg(v: number | null) {
  if (v == null) return "#1a1d22";
  const a = Math.min(1, Math.abs(v));
  return v >= 0 ? `rgba(16,160,80,${0.15 + 0.7 * a})` : `rgba(210,40,40,${0.15 + 0.7 * a})`;
}

export default function CORR({ ticker, args }: FnProps) {
  const initial = args.filter((a) => !["3M", "6M", "1Y", "3Y", "5Y"].includes(a));
  const [list, setList] = useState<string>((initial.length ? initial : [ticker || "AAPL", "MSFT", "SPY", "TLT", "GLD"]).join(" "));
  const [applied, setApplied] = useState(list);
  const [period, setPeriod] = useState(args.find((a) => ["3M", "6M", "1Y", "3Y", "5Y"].includes(a)) || "1Y");
  const syms = applied.toUpperCase().split(/[\s,]+/).filter(Boolean);
  const { data, error, loading } = useApi<Resp>(syms.length >= 2 ? `/api/corr?symbols=${syms.map(encodeURIComponent).join(",")}&period=${period}` : null);
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <input className="inp" style={{ flex: 1, minWidth: 200 }} value={list} onChange={(e) => setList(e.target.value.toUpperCase())} onKeyDown={(e) => e.key === "Enter" && setApplied(list)} placeholder="tickers separated by spaces ⏎" />
        <button className="btn sm" onClick={() => setApplied(list)}>RUN</button>
        {["3M", "6M", "1Y", "3Y", "5Y"].map((p) => <button key={p} className={`btn sm ${period === p ? "on" : ""}`} onClick={() => setPeriod(p)}>{p}</button>)}
        {data && <button className="btn sm" onClick={() => downloadCSV(`correlation-${period}`, ["", ...data.symbols], data.symbols.map((s, i) => [s, ...data.matrix[i].map((v) => (v == null ? "" : v.toFixed(4)))]))}>CSV</button>}
      </div>
      {syms.length < 2 && <div className="empty">Enter at least two tickers.</div>}
      {loading && !data && <Loading what="correlations" />}
      {error && !data && <ErrorBox error={error} what="correlation matrix" />}
      {data && (
        <div className="pad" style={{ overflow: "auto" }}>
          <table style={{ borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <td />
                {data.symbols.map((s) => <td key={s} className="label num" style={{ padding: "2px 8px" }}>{s}</td>)}
                <td className="muted num" style={{ padding: "2px 8px" }} data-tip="Annualised volatility of daily log returns">Ann vol</td>
              </tr>
            </thead>
            <tbody>
              {data.symbols.map((a, i) => (
                <tr key={a}>
                  <td className="label" style={{ padding: "2px 8px" }}>{a}</td>
                  {data.matrix[i].map((v, j) => (
                    <td key={j} className="num" style={{ background: bg(v), padding: "4px 10px", color: "#fff", minWidth: 62 }} data-tip={`${a} vs ${data.symbols[j]}: ${v == null ? "N/A" : v.toFixed(4)}\n${data.method}\n${data.observations} daily returns, ${data.start} → ${data.end}`}>
                      {v == null ? "N/A" : fmt(v, 2)}
                    </td>
                  ))}
                  <td className="num muted" style={{ padding: "2px 8px" }}>{data.ann_vol_pct[a] == null ? "N/A" : `${fmt(data.ann_vol_pct[a], 1)}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="muted" style={{ marginTop: 6 }}>{data.method}. {data.observations} common trading days, {data.start} → {data.end}. Prices: FMP daily (Yahoo fallback).</div>
          {Object.keys(data.errors).length > 0 && (
            <div className="na" style={{ marginTop: 4 }}>Excluded: {Object.entries(data.errors).map(([k, v]) => `${k} (${v})`).join("; ")}</div>
          )}
        </div>
      )}
    </div>
  );
}
