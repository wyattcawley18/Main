import { useMemo, useState } from "react";
import { useApi } from "../core/hooks";
import { fmt, fmtInt, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface G {
  price: number;
  delta: number;
  gamma: number;
  theta: number;
  vega: number;
  rho: number;
}
interface Leg {
  contract: string;
  strike: number;
  last: number | null;
  bid: number | null;
  ask: number | null;
  mid: number | null;
  change: number | null;
  volume: number | null;
  oi: number | null;
  iv: number | null;
  itm: boolean;
  last_trade: string | null;
  greeks: G | null;
  greeks_na: string | null;
}
interface Resp {
  symbol: string;
  expiration: string;
  expirations: string[];
  days_to_expiry: number;
  spot: number | null;
  spot_meta: Meta | null;
  rows: { strike: number; call: Leg | null; put: Leg | null }[];
  model: { name: string; r: number | null; r_source: string; q: number; q_source: string; T_years: number };
  meta: Meta;
}

const COLS = ["oi", "volume", "iv", "delta", "gamma", "theta", "vega", "bid", "ask", "last"] as const;
const LABEL: Record<string, string> = { oi: "OI", volume: "Vol", iv: "IV %", delta: "Δ", gamma: "Γ", theta: "Θ/day", vega: "Vega", bid: "Bid", ask: "Ask", last: "Last" };

function cell(l: Leg | null, k: (typeof COLS)[number]) {
  if (!l) return null;
  if (k === "iv") return l.iv == null ? null : l.iv * 100;
  if (["delta", "gamma", "theta", "vega"].includes(k)) return l.greeks ? (l.greeks as any)[k] : null;
  return (l as any)[k];
}
function fmtCell(k: string, v: number | null) {
  if (v == null) return "N/A";
  if (k === "oi" || k === "volume") return fmtInt(v);
  if (k === "gamma") return fmt(v, 4);
  if (k === "delta") return fmt(v, 3);
  if (k === "iv") return fmt(v, 1);
  return fmt(v, 2);
}

export default function OPT({ ticker }: FnProps) {
  const [exp, setExp] = useState<string | null>(null);
  const [range, setRange] = useState(12);
  const { data, error, loading } = useApi<Resp>(ticker ? `/api/opt/${encodeURIComponent(ticker)}${exp ? `?exp=${exp}` : ""}` : null, 5 * 60 * 1000);
  const rows = useMemo(() => {
    if (!data) return [];
    if (!data.spot || range === 0) return data.rows;
    const i = data.rows.findIndex((r) => r.strike >= data.spot!);
    const c = i < 0 ? data.rows.length - 1 : i;
    return data.rows.slice(Math.max(0, c - range), c + range);
  }, [data, range]);
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} options`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} options`} />;
  if (!data) return null;
  const m = data.model;
  const modelTip = `${m.name}\nS = ${fmt(data.spot)} (${data.spot_meta?.source ?? "N/A"})\nT = ${data.days_to_expiry.toFixed(2)} days\nr = ${m.r == null ? "N/A" : (m.r * 100).toFixed(3) + "%"} — ${m.r_source}\nq = ${(m.q * 100).toFixed(3)}% — ${m.q_source}\nσ = each contract's implied volatility (Yahoo)\nΘ per calendar day; Vega per 1 vol point`;
  const legTip = (l: Leg | null) => (l ? `${l.contract}\nLast trade ${l.last_trade ?? "N/A"}\nMid ${fmt(l.mid)} · BS value ${l.greeks ? fmt(l.greeks.price) : "N/A"}${l.greeks_na ? `\nGreeks N/A — ${l.greeks_na}` : ""}\nρ ${l.greeks ? fmt(l.greeks.rho, 4) : "N/A"}\n${metaTip(data.meta)}` : "No contract at this strike");
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <select className="inp" value={data.expiration} onChange={(e) => setExp(e.target.value)} data-tip="Expiration">
          {data.expirations.map((e) => <option key={e}>{e}</option>)}
        </select>
        <span className="muted">{data.days_to_expiry.toFixed(1)}d</span>
        <span className="label" data-tip={metaTip(data.spot_meta)}>Spot {fmt(data.spot)}</span>
        <span className="muted">strikes ±</span>
        {[6, 12, 25, 0].map((n) => (
          <button key={n} className={`btn sm ${range === n ? "on" : ""}`} onClick={() => setRange(n)}>{n || "ALL"}</button>
        ))}
        <span className="muted" data-tip={modelTip} style={{ cursor: "help" }}>Greeks: BSM (hover)</span>
        <span style={{ marginLeft: "auto" }} />
        <span className="muted" data-tip={metaTip(data.meta)}>{data.meta.source} <Fresh meta={data.meta} /></span>
      </div>
      <div style={{ flex: 1, overflow: "auto" }}>
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <thead style={{ position: "sticky", top: 0, background: "var(--bg-2)", zIndex: 2 }}>
            <tr>
              <td colSpan={COLS.length} className="label" style={{ textAlign: "center" }}>CALLS</td>
              <td className="label" style={{ textAlign: "center", background: "var(--bg-3)" }}>STRIKE</td>
              <td colSpan={COLS.length} className="label" style={{ textAlign: "center" }}>PUTS</td>
            </tr>
            <tr className="label">
              {COLS.map((k) => <td key={`c${k}`} className="num" style={{ padding: "0 5px" }}>{LABEL[k]}</td>)}
              <td style={{ background: "var(--bg-3)" }} />
              {[...COLS].reverse().map((k) => <td key={`p${k}`} className="num" style={{ padding: "0 5px" }}>{LABEL[k]}</td>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.strike}>
                {COLS.map((k) => (
                  <td key={`c${k}`} className="num" style={{ padding: "0 5px", background: r.call?.itm ? "#1c1606" : undefined }} data-tip={legTip(r.call)}>
                    <span className={cell(r.call, k) == null ? "na" : ""}>{r.call ? fmtCell(k, cell(r.call, k)) : ""}</span>
                  </td>
                ))}
                <td className="num label" style={{ background: "var(--bg-3)", fontWeight: 700, padding: "0 8px", borderLeft: data.spot != null && Math.abs(r.strike - data.spot) < 1e-9 ? "2px solid var(--amber)" : undefined }}>{fmt(r.strike)}</td>
                {[...COLS].reverse().map((k) => (
                  <td key={`p${k}`} className="num" style={{ padding: "0 5px", background: r.put?.itm ? "#1c1606" : undefined }} data-tip={legTip(r.put)}>
                    <span className={cell(r.put, k) == null ? "na" : ""}>{r.put ? fmtCell(k, cell(r.put, k)) : ""}</span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="dt-foot">
        <span style={{ background: "#1c1606", padding: "0 4px" }}>shaded = in the money</span>
        <span>Greeks computed locally (Black-Scholes-Merton) from each contract's implied volatility</span>
      </div>
    </div>
  );
}
