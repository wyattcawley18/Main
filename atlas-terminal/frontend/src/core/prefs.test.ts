import { describe, expect, it } from "vitest";
import { aliasError, neighbour, numberLocale, pushRecent, resolveAlias, tzOption, type Alias } from "./prefs";

const FN = new Set(["DES", "CH", "PORT"]);

describe("aliases", () => {
  const aliases: Alias[] = [{ name: "MYTECH", kind: "layout", value: "Tech" }, { name: "AM", kind: "command", value: "SPY CH 1D; QQQ CH 1D ;; NEWS" }];
  it("resolves exact names only (case-insensitive)", () => {
    expect(resolveAlias(" mytech ", aliases)).toEqual({ kind: "layout", name: "Tech" });
    expect(resolveAlias("AM", aliases)).toEqual({ kind: "command", commands: ["SPY CH 1D", "QQQ CH 1D", "NEWS"] });
    expect(resolveAlias("MYTECH DES", aliases)).toBeNull();
    expect(resolveAlias("AAPL", aliases)).toBeNull();
  });
  it("validates names", () => {
    expect(aliasError({ name: "DES", kind: "command", value: "AAPL DES" }, [], FN)).toMatch(/function code/);
    expect(aliasError({ name: "9X", kind: "command", value: "X" }, [], FN)).toMatch(/starting with a letter/);
    expect(aliasError({ name: "A", kind: "command", value: "X" }, [], FN)).not.toBeNull();
    const dup = [{ name: "AM", kind: "command" as const, value: "x" }, { name: "am", kind: "command" as const, value: "y" }];
    expect(aliasError(dup[0], dup, FN)).toMatch(/twice/);
    expect(aliasError({ name: "TECH", kind: "layout", value: "" }, [], FN)).toMatch(/layout/);
    expect(aliasError({ name: "TECH", kind: "layout", value: "Tech" }, [], FN)).toBeNull();
  });
});

describe("recent tickers", () => {
  it("moves to front, dedupes, caps", () => {
    expect(pushRecent(["MSFT", "AAPL"], "aapl")).toEqual(["AAPL", "MSFT"]);
    expect(pushRecent(["A", "B", "C"], "D", 3)).toEqual(["D", "A", "B"]);
  });
});

describe("panel navigation", () => {
  // 2×2 grid: 0 1 / 2 3
  const grid = [{ left: 0, top: 0, width: 100, height: 100 }, { left: 100, top: 0, width: 100, height: 100 },
    { left: 0, top: 100, width: 100, height: 100 }, { left: 100, top: 100, width: 100, height: 100 }];
  it("moves in each direction and stops at edges", () => {
    expect(neighbour(grid, 0, "right")).toBe(1);
    expect(neighbour(grid, 0, "down")).toBe(2);
    expect(neighbour(grid, 3, "up")).toBe(1);
    expect(neighbour(grid, 3, "left")).toBe(2);
    expect(neighbour(grid, 0, "left")).toBeNull();
    expect(neighbour(grid, 0, "up")).toBeNull();
  });
  it("prefers the panel straight ahead over a diagonal one", () => {
    const rows = [{ left: 0, top: 0, width: 100, height: 200 }, { left: 100, top: 0, width: 100, height: 100 }, { left: 100, top: 100, width: 100, height: 100 }];
    expect(neighbour(rows, 1, "down")).toBe(2);
    expect(neighbour(rows, 2, "left")).toBe(0);
  });
});

describe("formats", () => {
  it("number locales", () => {
    const f = (fmt: Parameters<typeof numberLocale>[0]) => {
      const { locale, grouping } = numberLocale(fmt);
      return new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: grouping }).format(1234567.891);
    };
    expect(f("en-US")).toBe("1,234,567.89");
    expect(f("de-DE")).toBe("1.234.567,89");
    expect(f("en-IN")).toBe("12,34,567.89");
    expect(f("plain")).toBe("1234567.89");
  });
  it("time zone option", () => {
    expect(tzOption("local")).toBeUndefined();
    expect(tzOption("UTC")).toBe("UTC");
  });
});
