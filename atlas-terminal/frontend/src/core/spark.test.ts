import { describe, expect, it } from "vitest";
import { barPct, sparkPath } from "./spark";

describe("sparkPath", () => {
  it("maps first/last points to the box edges and keeps every point", () => {
    const g = sparkPath([["2026-01-01", 1], ["2026-01-02", 3], ["2026-01-03", 2]], 100, 20, 0);
    expect(g.path).toBe("M0.0,20.0L50.0,0.0L100.0,10.0");
    expect(g.min).toBe(1);
    expect(g.max).toBe(3);
    expect(g.last).toEqual([100, 10]);
  });
  it("x is proportional to time, not index (irregular spacing)", () => {
    const g = sparkPath([["2026-01-01", 1], ["2026-01-02", 2], ["2026-01-11", 3]], 100, 10, 0);
    expect(g.path.split("L")[1]).toBe("10.0,5.0");
  });
  it("flat series sits mid-height; empty series has no path", () => {
    expect(sparkPath([["2026-01-01", 5], ["2026-01-02", 5]], 10, 10, 0).path).toBe("M0.0,5.0L10.0,5.0");
    expect(sparkPath([], 10, 10).path).toBe("");
  });
  it("ignores non-finite values instead of inventing them", () => {
    expect(sparkPath([["2026-01-01", NaN], ["2026-01-02", 1]], 10, 10, 0).path).toBe("M5.0,5.0");
  });
});

describe("barPct", () => {
  it("scales by the largest absolute value and caps at 100", () => {
    expect(barPct(5, 10)).toBe(50);
    expect(barPct(-10, 10)).toBe(100);
    expect(barPct(20, 10)).toBe(100);
    expect(barPct(1, 0)).toBe(0);
  });
});
