import { describe, expect, it } from "vitest";
import { squarify } from "./treemap";

describe("squarify", () => {
  it("fills the rectangle and preserves area proportions", () => {
    const items = [6, 6, 4, 3, 2, 2, 1].map((v, i) => ({ value: v, data: i }));
    const out = squarify(items, { x: 0, y: 0, w: 600, h: 400 });
    expect(out).toHaveLength(7);
    const area = out.reduce((a, r) => a + r.w * r.h, 0);
    expect(area).toBeCloseTo(600 * 400, 3);
    const first = out.find((r) => r.data === 0)!;
    expect(first.w * first.h).toBeCloseTo((6 / 24) * 240000, 3);
    for (const r of out) {
      expect(r.x).toBeGreaterThanOrEqual(-1e-6);
      expect(r.x + r.w).toBeLessThanOrEqual(600 + 1e-6);
    }
  });
  it("ignores non-positive values", () => {
    expect(squarify([{ value: 0, data: 1 }, { value: -2, data: 2 }], { x: 0, y: 0, w: 10, h: 10 })).toEqual([]);
  });
});
