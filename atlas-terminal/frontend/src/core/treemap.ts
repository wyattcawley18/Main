/** Squarified treemap (Bruls, Huizing, van Wijk). Lays out positive values inside a rectangle. */
export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface Item<T> {
  value: number;
  data: T;
}
export type Placed<T> = Rect & { data: T; value: number };

function worst(row: number[], side: number): number {
  const s = row.reduce((a, b) => a + b, 0);
  if (!s || !side) return Infinity;
  const mx = Math.max(...row);
  const mn = Math.min(...row);
  return Math.max((side * side * mx) / (s * s), (s * s) / (side * side * mn));
}

export function squarify<T>(items: Item<T>[], rect: Rect): Placed<T>[] {
  const vals = items.filter((i) => i.value > 0).sort((a, b) => b.value - a.value);
  const total = vals.reduce((a, b) => a + b.value, 0);
  if (!total || rect.w <= 0 || rect.h <= 0) return [];
  const scale = (rect.w * rect.h) / total;
  const areas = vals.map((v) => ({ area: v.value * scale, item: v }));
  const out: Placed<T>[] = [];
  let { x, y, w, h } = rect;
  let i = 0;
  while (i < areas.length) {
    const side = Math.min(w, h);
    const row: typeof areas = [areas[i]];
    i++;
    while (i < areas.length) {
      const cur = row.map((r) => r.area);
      const next = [...cur, areas[i].area];
      if (worst(next, side) <= worst(cur, side)) {
        row.push(areas[i]);
        i++;
      } else break;
    }
    const rowArea = row.reduce((a, b) => a + b.area, 0);
    if (w >= h) {
      const rw = rowArea / h;
      let yy = y;
      for (const r of row) {
        const rh = r.area / rw;
        out.push({ x, y: yy, w: rw, h: rh, data: r.item.data, value: r.item.value });
        yy += rh;
      }
      x += rw;
      w -= rw;
    } else {
      const rh = rowArea / w;
      let xx = x;
      for (const r of row) {
        const rw = r.area / rh;
        out.push({ x: xx, y, w: rw, h: rh, data: r.item.data, value: r.item.value });
        xx += rw;
      }
      y += rh;
      h -= rh;
    }
  }
  return out;
}
