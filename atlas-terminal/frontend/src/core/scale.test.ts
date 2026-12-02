import { describe, expect, it } from "vitest";
import { linear, nearestIndex, niceStep, niceTicks } from "./scale";

describe("scale", () => {
  it("linear maps domain to range (incl. inverted y)", () => {
    const y = linear(-100, 100, 200, 0);
    expect(y(-100)).toBe(200);
    expect(y(0)).toBe(100);
    expect(y(100)).toBe(0);
  });
  it("nice steps", () => {
    expect(niceStep(100)).toBe(20);
    expect(niceStep(7)).toBe(2);
    expect(niceStep(0.9)).toBeCloseTo(0.2);
  });
  it("nice ticks cover the range on round numbers", () => {
    expect(niceTicks(731, 757)).toEqual([735, 740, 745, 750, 755]);
    expect(niceTicks(-563.5, 436.5)).toEqual([-400, -200, 0, 200, 400]);
    expect(niceTicks(5, 5)).toEqual([5]);
    expect(niceTicks(NaN, 5)).toEqual([]);
  });
  it("nearest grid index", () => {
    expect(nearestIndex([1, 2, 4, 8], 3.1)).toBe(2);
    expect(nearestIndex([1, 2, 4, 8], 0)).toBe(0);
    expect(nearestIndex([1, 2, 4, 8], 100)).toBe(3);
    expect(nearestIndex([], 1)).toBe(-1);
  });
});
