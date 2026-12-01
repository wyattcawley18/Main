import { useMemo } from "react";
import { useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtChg, fmtInt, fmtPct, fmtTime, metaTip } from "../core/format";
import { useStore } from "../core/store";
import type { QuoteEntry } from "../core/types";
import { Fresh } from "./Val";

export interface QRow {
  symbol: string;
  name: string;
  tag?: string;
  open?: boolean;
  entry?: QuoteEntry;
}

/** Grouped live quote tables (WM, CMDTY). Initial snapshot from REST, live updates via WebSocket. */
export function QuoteGroups({ groups, panel, showVolume, decimalsFor }: { groups: { title: string; rows: QRow[] }[]; panel: number; showVolume?: boolean; decimalsFor?: (sym: string) => number }) {
  const syms = useMemo(() => groups.flatMap((g) => g.rows.map((r) => r.symbol)), [groups]);
  const live = useLiveQuotes(syms);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);
  return (
    <div className="pad">
      {groups.map((g) => (
        <div key={g.title}>
          <div className="section-h">{g.title.toUpperCase()}</div>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr className="label">
                <td>Name</td>
                <td>Ticker</td>
                {g.rows.some((r) => r.tag) && <td>Type</td>}
                <td className="num">Last</td>
                <td className="num">Chg</td>
                <td className="num">Chg %</td>
                <td className="num">High</td>
                <td className="num">Low</td>
                {showVolume && <td className="num">Volume</td>}
                <td className="num">Updated</td>
                <td>Status</td>
              </tr>
            </thead>
            <tbody>
              {g.rows.map((r) => {
                const q = live[r.symbol]?.data ? live[r.symbol] : r.entry;
                const d = q?.data;
                const tip = q?.meta ? metaTip(q.meta) : q?.error ? `N/A — ${q.error.reason}` : "waiting for data";
                const dec = decimalsFor?.(r.symbol) ?? 2;
                return (
                  <tr key={r.symbol} style={{ cursor: "pointer" }} onClick={() => setTicker(panel, r.symbol)} onDoubleClick={() => run(panel, `${r.symbol} CH`)} data-tip={`${tip}\nClick: send to linked panels · Double-click: chart`}>
                    <td className="label">
                      {r.open !== undefined && <span className={`dot ${r.open ? "green" : "red"}`} style={{ marginRight: 5 }} />}
                      {r.name}
                    </td>
                    <td className="muted">{r.symbol}</td>
                    {g.rows.some((x) => x.tag) && <td className={r.tag === "FUTURE" ? "label" : "muted"}>{r.tag}</td>}
                    {d ? (
                      <>
                        <td className="num">{fmt(d.last, dec)}</td>
                        <td className={`num ${cls(d.change)}`}>{fmtChg(d.change, dec)}</td>
                        <td className={`num ${cls(d.change_pct)}`}>{fmtPct(d.change_pct)}</td>
                        <td className="num">{fmt(d.high, dec)}</td>
                        <td className="num">{fmt(d.low, dec)}</td>
                        {showVolume && <td className="num">{fmtInt(d.volume)}</td>}
                        <td className="num muted">{fmtTime(q?.meta?.as_of)}</td>
                        <td>
                          <Fresh meta={q?.meta} />
                        </td>
                      </>
                    ) : (
                      <td colSpan={showVolume ? 8 : 7} className="na">
                        N/A — {q?.error?.reason || "waiting for data"}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
