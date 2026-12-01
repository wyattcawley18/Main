import { describe, expect, it } from "vitest";
import { parseCommand } from "./commands";
import { score, searchSymbols } from "./fuzzy";

describe("parseCommand", () => {
  it("TICKER FUNCTION", () => expect(parseCommand("aapl des")).toEqual({ ticker: "AAPL", fn: "DES", args: [] }));
  it("FUNCTION alone", () => expect(parseCommand("FIN")).toEqual({ fn: "FIN", args: [] }));
  it("TICKER alone", () => expect(parseCommand("msft")).toEqual({ ticker: "MSFT", args: [] }));
  it("args", () => expect(parseCommand("AAPL CH 5Y")).toEqual({ ticker: "AAPL", fn: "CH", args: ["5Y"] }));
  it("FUNCTION TICKER", () => expect(parseCommand("DES NVDA")).toEqual({ fn: "DES", ticker: "NVDA", args: [] }));
  it("CH span is not a ticker", () => expect(parseCommand("CH 1Y")).toEqual({ fn: "CH", args: ["1Y"] }));
  it("index symbol", () => expect(parseCommand("^GSPC CH")).toEqual({ ticker: "^GSPC", fn: "CH", args: [] }));
  it("garbage", () => expect(parseCommand("hello world foo")).toBeNull());
  it("13F reverse lookup", () => expect(parseCommand("aapl inst")).toEqual({ ticker: "AAPL", fn: "INST", args: [] }));
  it("ETF overlap, function first", () => expect(parseCommand("ETF QQQ XLK")).toEqual({ fn: "ETF", ticker: "QQQ", args: ["XLK"] }));
  it("ETF overlap, ticker first", () => expect(parseCommand("qqq etf xlk")).toEqual({ ticker: "QQQ", fn: "ETF", args: ["XLK"] }));
  it("earnings", () => expect(parseCommand("NVDA EARN")).toEqual({ ticker: "NVDA", fn: "EARN", args: [] }));
  it("macro alone", () => expect(parseCommand("MACRO")).toEqual({ fn: "MACRO", args: [] }));
  it("insider feed alone", () => expect(parseCommand("INSD")).toEqual({ fn: "INSD", args: [] }));
});

describe("fuzzy", () => {
  it("ranks exact > prefix > contains", () => {
    expect(score("aap", "AAPL")).toBeGreaterThan(score("aap", "XAAP"));
    expect(score("AAPL", "AAPL")).toBe(1000);
    expect(score("zz", "AAPL")).toBe(-1);
  });
  it("finds by company name", () => {
    const rows = [
      { s: "AAPL", n: "Apple Inc.", x: "Nasdaq" },
      { s: "MSFT", n: "MICROSOFT CORP", x: "Nasdaq" },
      { s: "APLE", n: "Apple Hospitality REIT", x: "NYSE" },
    ];
    expect(searchSymbols(rows, "microsoft")[0].s).toBe("MSFT");
    expect(searchSymbols(rows, "AAPL")[0].s).toBe("AAPL");
  });
});
