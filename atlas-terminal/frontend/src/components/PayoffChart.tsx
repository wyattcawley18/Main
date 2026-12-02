import { useEffect, useRef, useState } from "react";
import { fmt, fmtChg } from "../core/format";
import { linear, nearestIndex, niceTicks } from "../core/scale";

/** P&L vs underlying price. `expiry` = exact payoff at expiration; `today` = model (BSM) value now. */
export function PayoffChart({ grid, expiry, today, spot, breakevens, height = 260 }: {
  grid: number[];
  expiry: number[] | null;
  today: number[] | null;
  spot: number;
  breakevens: number[] | null;
  height?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(640);
  const [hover, setHover] = useState<number | null>(null);
  const pad = { l: 64, r: 12, t: 10, b: 24 };
  useEffect(() => {
    if (typeof ResizeObserver === "undefined" || !ref.current) return;
    const ro = new ResizeObserver((e) => setW(Math.max(320, e[0].contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  const ys = [...(expiry ?? []), ...(today ?? []), 0];
  const lo = Math.min(...ys), hi = Math.max(...ys);
  const padY = (hi - lo) * 0.08 || 1;
  const x = linear(grid[0], grid[grid.length - 1], pad.l, w - pad.r);
  const y = linear(lo - padY, hi + padY, height - pad.b, pad.t);
  const path = (vals: number[]) => vals.map((v, i) => `${i ? "L" : "M"}${x(grid[i]).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const xt = niceTicks(grid[0], grid[grid.length - 1], 8);
  const yt = niceTicks(lo - padY, hi + padY, 6);
  const i = hover;
  return (
    <div ref={ref} style={{ position: "relative", width: "100%" }}>
      <svg width={w} height={height}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGElement).getBoundingClientRect();
          const px = e.clientX - r.left;
          const price = grid[0] + ((px - pad.l) / (w - pad.l - pad.r)) * (grid[grid.length - 1] - grid[0]);
          setHover(nearestIndex(grid, price));
        }}
        onMouseLeave={() => setHover(null)}>
        {yt.map((v) => (
          <g key={`y${v}`}>
            <line x1={pad.l} x2={w - pad.r} y1={y(v)} y2={y(v)} stroke={v === 0 ? "var(--line-2)" : "var(--chart-grid)"} />
            <text x={pad.l - 4} y={y(v) + 3} textAnchor="end" fontSize={10} fill="var(--muted)">{fmt(v, 0)}</text>
          </g>
        ))}
        {xt.map((v) => (
          <text key={`x${v}`} x={x(v)} y={height - 8} textAnchor="middle" fontSize={10} fill="var(--muted)">{fmt(v, v % 1 ? 1 : 0)}</text>
        ))}
        {expiry && (
          <>
            <path d={`${path(expiry)}L${x(grid[grid.length - 1])},${y(0)}L${x(grid[0])},${y(0)}Z`} fill="#22d36b14" stroke="none" />
            <path d={path(expiry)} fill="none" stroke="#ffa62b" strokeWidth={2} />
          </>
        )}
        {today && <path d={path(today)} fill="none" stroke="#4fb3ff" strokeWidth={1.3} strokeDasharray="5 3" />}
        <line x1={x(spot)} x2={x(spot)} y1={pad.t} y2={height - pad.b} stroke="var(--muted)" strokeDasharray="2 3" />
        <text x={x(spot) + 3} y={pad.t + 9} fontSize={10} fill="var(--label)">spot {fmt(spot)}</text>
        {(breakevens ?? []).map((b) => (
          <g key={`be${b}`}>
            <circle cx={x(b)} cy={y(0)} r={3} fill="var(--label)" />
            <text x={x(b)} y={y(0) - 6} textAnchor="middle" fontSize={9} fill="var(--label)">BE {fmt(b)}</text>
          </g>
        ))}
        {i != null && i >= 0 && (
          <line x1={x(grid[i])} x2={x(grid[i])} y1={pad.t} y2={height - pad.b} stroke="#ffa62b55" />
        )}
      </svg>
      <div className="muted" style={{ position: "absolute", right: 14, top: 4, fontSize: 11, textAlign: "right", pointerEvents: "none" }}>
        <span style={{ color: "#ffa62b" }}>━ at expiration</span>{"  "}<span style={{ color: "#4fb3ff" }}>┅ today (model)</span>
        {i != null && i >= 0 && (
          <div className="label">
            price {fmt(grid[i])} · exp {expiry ? fmtChg(expiry[i]) : "N/A"} · today {today ? fmtChg(today[i]) : "N/A"}
          </div>
        )}
      </div>
    </div>
  );
}
