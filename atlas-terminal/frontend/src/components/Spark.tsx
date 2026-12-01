import { barPct, sparkPath } from "../core/spark";

export function Spark({ points, w = 120, h = 28, tip }: { points: [string, number][]; w?: number; h?: number; tip?: string }) {
  if (!points.length) return <span className="na" data-tip="no observations">N/A</span>;
  const g = sparkPath(points, w, h);
  const up = points[points.length - 1][1] >= points[0][1];
  return (
    <svg width={w} height={h} style={{ display: "block" }} data-tip={tip}>
      <path d={g.path} fill="none" stroke={up ? "var(--up)" : "var(--down)"} strokeWidth={1.2} />
      {g.last && <circle cx={g.last[0]} cy={g.last[1]} r={1.8} fill="var(--label)" />}
    </svg>
  );
}

export function Bars({ rows, fmtV, onClick }: { rows: { name: string; v: number; tip?: string }[]; fmtV: (v: number) => string; onClick?: (name: string) => void }) {
  const max = Math.max(0, ...rows.map((r) => Math.abs(r.v)));
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(90px, max-content) 1fr 64px", gap: "1px 6px", alignItems: "center" }}>
      {rows.map((r) => (
        <div key={r.name} style={{ display: "contents", cursor: onClick ? "pointer" : undefined }} onClick={() => onClick?.(r.name)} data-tip={r.tip}>
          <span className="label" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{r.name}</span>
          <span style={{ background: "var(--bg-3)", height: 9 }}>
            <span style={{ display: "block", height: "100%", width: `${barPct(r.v, max)}%`, background: r.v < 0 ? "var(--down)" : "var(--amber-dim)" }} />
          </span>
          <span className="num">{fmtV(r.v)}</span>
        </div>
      ))}
    </div>
  );
}
