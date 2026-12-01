import { describe, expect, it } from "vitest";
import { bondAnalytics, solveTVM, ytmFromPrice } from "./finance";

describe("bond", () => {
  const b = { face: 100, couponRate: 0.05, years: 10, freq: 2 };
  it("par bond prices at par when ytm = coupon", () => {
    const a = bondAnalytics(b, 0.05);
    expect(a.clean).toBeCloseTo(100, 8);
    expect(a.accrued).toBeCloseTo(0, 10);
  });
  it("textbook duration/convexity (10y 5% semiannual at 5%)", () => {
    const a = bondAnalytics(b, 0.05);
    expect(a.macaulay).toBeCloseTo(7.989, 2);
    expect(a.modified).toBeCloseTo(7.795, 2);
    expect(a.convexity).toBeCloseTo(73.6287, 3); // verified by finite differences: (P(y-h)+P(y+h)-2P)/(P·h²)
  });
  it("zero coupon duration = maturity", () => {
    const z = bondAnalytics({ face: 100, couponRate: 0, years: 5, freq: 1 }, 0.04);
    expect(z.clean).toBeCloseTo(100 / 1.04 ** 5, 8);
    expect(z.macaulay).toBeCloseTo(5, 10);
  });
  it("ytm round-trips", () => {
    const p = bondAnalytics(b, 0.0637).clean;
    expect(ytmFromPrice(b, p)!).toBeCloseTo(0.0637, 8);
  });
  it("fractional maturity has accrued interest", () => {
    const a = bondAnalytics({ face: 100, couponRate: 0.06, years: 2.25, freq: 2 }, 0.06);
    expect(a.accrued).toBeCloseTo(1.5, 8); // half of the 3.00 semiannual coupon elapsed
  });
});

describe("tvm", () => {
  it("fv of a lump sum", () => expect(solveTVM({ n: 10, rate: 0.05, pv: -1000, pmt: 0, begin: false }, "fv")!).toBeCloseTo(1628.894627, 5));
  it("mortgage payment", () => expect(solveTVM({ n: 360, rate: 0.06 / 12, pv: 300000, fv: 0, begin: false }, "pmt")!).toBeCloseTo(-1798.65, 2));
  it("annuity due", () => expect(solveTVM({ n: 5, rate: 0.1, pmt: -100, fv: 0, begin: true }, "pv")!).toBeCloseTo(416.9865, 3));
  it("solves rate", () => expect(solveTVM({ n: 10, pv: -1000, pmt: 0, fv: 2000, begin: false }, "rate")!).toBeCloseTo(0.071773, 5));
  it("solves n", () => expect(solveTVM({ rate: 0.07, pv: -1000, pmt: 0, fv: 2000, begin: false }, "n")!).toBeCloseTo(10.2448, 3));
  it("zero rate", () => expect(solveTVM({ n: 12, rate: 0, pv: -1200, fv: 0, begin: false }, "pmt")!).toBeCloseTo(100, 10));
});
