/** Sparkline geometry: maps real observations to an SVG path. No smoothing or interpolation —
 * each vertex is an actual data point; x is proportional to time, y is min–max scaled. */
export interface SparkGeom {
  path: string;
  min: number;
  max: number;
  last: [number, number] | null;
}

export function sparkPath(points: [string, number][], w: number, h: number, pad = 1): SparkGeom {
  const pts = points.filter((p) => Number.isFinite(p[1]));
  if (pts.length === 0) return { path: "", min: NaN, max: NaN, last: null };
  const ts = pts.map((p) => Date.parse(p[0]));
  const vs = pts.map((p) => p[1]);
  const t0 = Math.min(...ts), t1 = Math.max(...ts);
  const min = Math.min(...vs), max = Math.max(...vs);
  const xs = (t: number) => (t1 === t0 ? w / 2 : pad + ((t - t0) / (t1 - t0)) * (w - 2 * pad));
  const ys = (v: number) => (max === min ? h / 2 : pad + (1 - (v - min) / (max - min)) * (h - 2 * pad));
  const coords = pts.map((_, i) => [xs(ts[i]), ys(vs[i])] as [number, number]);
  const path = coords.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  return { path, min, max, last: coords[coords.length - 1] };
}

/** Horizontal bar width (0–100 %) relative to the largest absolute value in a list. */
export function barPct(v: number, maxAbs: number): number {
  if (!Number.isFinite(v) || !Number.isFinite(maxAbs) || maxAbs <= 0) return 0;
  return Math.min(100, (Math.abs(v) / maxAbs) * 100);
}
