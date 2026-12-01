import { describe, expect, it } from "vitest";
import { bollinger, ema, macd, normalizePct, rsi, sma } from "./indicators";

describe("indicators", () => {
  it("sma", () => {
    expect(sma([1, 2, 3, 4, 5], 3)).toEqual([null, null, 2, 3, 4]);
  });
  it("ema seeds with sma", () => {
    const e = ema([1, 2, 3, 4, 5], 3);
    expect(e[2]).toBeCloseTo(2);
    expect(e[3]).toBeCloseTo(3);
    expect(e[4]).toBeCloseTo(4);
  });
  it("bollinger of constant series has zero width", () => {
    const b = bollinger([5, 5, 5, 5, 5], 3, 2);
    expect(b.upper[4]).toBe(5);
    expect(b.lower[4]).toBe(5);
  });
  it("rsi is 100 for strictly rising and ~0 for falling", () => {
    const up = rsi(Array.from({ length: 30 }, (_, i) => i + 1), 14);
    expect(up[29]).toBe(100);
    const down = rsi(Array.from({ length: 30 }, (_, i) => 30 - i), 14);
    expect(down[29]).toBeCloseTo(0);
  });
  it("macd hist = line - signal", () => {
    const vals = Array.from({ length: 60 }, (_, i) => 100 + Math.sin(i / 3) * 5 + i * 0.2);
    const m = macd(vals);
    const i = 59;
    expect(m.hist[i]!).toBeCloseTo(m.line[i]! - m.signal[i]!);
  });
  it("normalizePct", () => {
    expect(normalizePct([50, 55, 45])).toEqual([0, 10.000000000000009, -9.999999999999998]);
  });
});
