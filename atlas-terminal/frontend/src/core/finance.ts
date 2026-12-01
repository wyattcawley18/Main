/** Fixed-income and time-value-of-money maths (computed locally, no data needed). */

export interface Bond {
  face: number;
  couponRate: number; // annual, decimal
  years: number; // years to maturity (may be fractional)
  freq: number; // coupons per year
}

/** Cash-flow schedule from today: times in years, amounts. A fractional first period is handled by
 *  discounting from the next coupon date (clean price = dirty − accrued). */
function flows(b: Bond) {
  const n = Math.ceil(b.years * b.freq - 1e-9);
  const c = (b.face * b.couponRate) / b.freq;
  const firstT = b.years - (n - 1) / b.freq; // time to first coupon
  const out: { t: number; cf: number }[] = [];
  for (let k = 0; k < n; k++) out.push({ t: firstT + k / b.freq, cf: c + (k === n - 1 ? b.face : 0) });
  const accruedFrac = 1 - firstT * b.freq; // share of current coupon period elapsed
  return { out, accrued: c * Math.max(0, accruedFrac) };
}

export function bondAnalytics(b: Bond, ytm: number) {
  const { out, accrued } = flows(b);
  const y = ytm / b.freq;
  let dirty = 0;
  let wt = 0;
  let cx = 0;
  for (const { t, cf } of out) {
    const k = t * b.freq;
    const df = Math.pow(1 + y, -k);
    dirty += cf * df;
    wt += t * cf * df;
    cx += cf * df * k * (k + 1);
  }
  const macaulay = wt / dirty;
  const modified = macaulay / (1 + y);
  const convexity = cx / (dirty * Math.pow(1 + y, 2) * b.freq * b.freq);
  const clean = dirty - accrued;
  const dv01 = (modified * dirty) / 10000;
  return { clean, dirty, accrued, macaulay, modified, convexity, dv01, currentYield: (b.face * b.couponRate) / clean };
}

/** Solve YTM from a clean price (bisection on a monotone function). */
export function ytmFromPrice(b: Bond, clean: number): number | null {
  if (!(clean > 0)) return null;
  let lo = -0.99;
  let hi = 5;
  const f = (y: number) => bondAnalytics(b, y).clean - clean;
  if (f(lo) * f(hi) > 0) return null;
  for (let i = 0; i < 200; i++) {
    const mid = (lo + hi) / 2;
    if (f(lo) * f(mid) <= 0) hi = mid;
    else lo = mid;
    if (hi - lo < 1e-12) break;
  }
  return (lo + hi) / 2;
}

// ------------------------------------------------------------------ TVM (financial-calculator sign convention)
export interface TVM {
  n: number;
  rate: number; // per period, decimal
  pv: number;
  pmt: number;
  fv: number;
  begin: boolean;
}

/** Residual of the TVM equation: PV(1+i)^n + PMT(1+i·b)((1+i)^n − 1)/i + FV = 0 */
export function tvmResidual(t: TVM): number {
  const { n, rate: i, pv, pmt, fv, begin } = t;
  if (Math.abs(i) < 1e-12) return pv + pmt * n + fv;
  const g = Math.pow(1 + i, n);
  return pv * g + pmt * (1 + i * (begin ? 1 : 0)) * ((g - 1) / i) + fv;
}

export function solveTVM(t: Partial<TVM>, target: "n" | "rate" | "pv" | "pmt" | "fv"): number | null {
  const base: TVM = { n: 0, rate: 0, pv: 0, pmt: 0, fv: 0, begin: false, ...t };
  const { n, rate: i, pv, pmt, fv, begin } = base;
  const b = begin ? 1 : 0;
  if (target === "fv") {
    if (Math.abs(i) < 1e-12) return -(pv + pmt * n);
    const g = Math.pow(1 + i, n);
    return -(pv * g + pmt * (1 + i * b) * ((g - 1) / i));
  }
  if (target === "pv") {
    if (Math.abs(i) < 1e-12) return -(fv + pmt * n);
    const g = Math.pow(1 + i, n);
    return -(fv + pmt * (1 + i * b) * ((g - 1) / i)) / g;
  }
  if (target === "pmt") {
    if (n <= 0) return null;
    if (Math.abs(i) < 1e-12) return -(pv + fv) / n;
    const g = Math.pow(1 + i, n);
    return -(pv * g + fv) / ((1 + i * b) * ((g - 1) / i));
  }
  // n or rate: numeric root finding
  const f = (x: number) => tvmResidual({ ...base, [target]: x });
  let lo = target === "rate" ? -0.99 : 0;
  let hi = target === "rate" ? 10 : 10000;
  let flo = f(lo);
  const fhi = f(hi);
  if (!isFinite(flo) || !isFinite(fhi) || flo * fhi > 0) {
    // scan for a sign change
    let prev = lo;
    let fprev = flo;
    const steps = 2000;
    let found = false;
    for (let k = 1; k <= steps; k++) {
      const x = lo + ((hi - lo) * k) / steps;
      const fx = f(x);
      if (isFinite(fx) && isFinite(fprev) && fprev * fx <= 0) {
        lo = prev;
        hi = x;
        flo = fprev;
        found = true;
        break;
      }
      prev = x;
      fprev = fx;
    }
    if (!found) return null;
  }
  for (let k = 0; k < 300; k++) {
    const mid = (lo + hi) / 2;
    const fm = f(mid);
    if (flo * fm <= 0) hi = mid;
    else {
      lo = mid;
      flo = fm;
    }
    if (Math.abs(hi - lo) < 1e-12) break;
  }
  return (lo + hi) / 2;
}
