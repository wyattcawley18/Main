import { useMemo, useState } from "react";
import { bondAnalytics, solveTVM, ytmFromPrice } from "../core/finance";
import { fmt } from "../core/format";
import type { FnProps } from ".";

function Num({ label, value, onChange, suffix, tip }: { label: string; value: string; onChange: (v: string) => void; suffix?: string; tip?: string }) {
  return (
    <label style={{ display: "flex", gap: 6, alignItems: "center", margin: "2px 0" }} data-tip={tip}>
      <span className="label" style={{ width: 170 }}>{label}</span>
      <input className="inp" style={{ width: 110, textAlign: "right" }} value={value} onChange={(e) => onChange(e.target.value)} />
      <span className="muted">{suffix}</span>
    </label>
  );
}
function Out({ label, value, tip }: { label: string; value: string; tip?: string }) {
  return (
    <>
      <span className="k" data-tip={tip}>{label}</span>
      <span className="v label">{value}</span>
    </>
  );
}

function Bond() {
  const [face, setFace] = useState("100");
  const [coupon, setCoupon] = useState("5");
  const [years, setYears] = useState("10");
  const [freq, setFreq] = useState("2");
  const [mode, setMode] = useState<"ytm" | "price">("ytm");
  const [ytm, setYtm] = useState("5");
  const [price, setPrice] = useState("100");
  const res = useMemo(() => {
    const b = { face: Number(face), couponRate: Number(coupon) / 100, years: Number(years), freq: Number(freq) };
    if (!(b.face > 0 && b.years > 0 && [1, 2, 4, 12].includes(b.freq) && b.couponRate >= 0)) return { err: "Enter face > 0, maturity > 0, coupon ≥ 0, frequency 1/2/4/12" };
    const y = mode === "ytm" ? Number(ytm) / 100 : ytmFromPrice(b, Number(price));
    if (y == null || !isFinite(y)) return { err: "No yield solves this price" };
    return { y, ...bondAnalytics(b, y) };
  }, [face, coupon, years, freq, mode, ytm, price]);
  return (
    <div>
      <div className="section-h">BOND CALCULATOR</div>
      <Num label="Face value" value={face} onChange={setFace} />
      <Num label="Annual coupon" value={coupon} onChange={setCoupon} suffix="%" />
      <Num label="Years to maturity" value={years} onChange={setYears} suffix="yrs (fractional OK)" tip="Fractional maturities price with accrued interest; clean = dirty − accrued" />
      <Num label="Coupons per year" value={freq} onChange={setFreq} suffix="1 / 2 / 4 / 12" />
      <div style={{ margin: "4px 0" }}>
        <button className={`btn sm ${mode === "ytm" ? "on" : ""}`} onClick={() => setMode("ytm")}>YTM → PRICE</button>{" "}
        <button className={`btn sm ${mode === "price" ? "on" : ""}`} onClick={() => setMode("price")}>PRICE → YTM</button>
      </div>
      {mode === "ytm" ? <Num label="Yield to maturity" value={ytm} onChange={setYtm} suffix="% (bond-equivalent)" /> : <Num label="Clean price" value={price} onChange={setPrice} suffix="per face" />}
      {"err" in res ? (
        <div className="na pad">{res.err}</div>
      ) : (
        <div className="kv" style={{ marginTop: 6, maxWidth: 420 }}>
          <Out label="Yield to maturity" value={`${fmt(res.y * 100, 4)}%`} />
          <Out label="Clean price" value={fmt(res.clean, 4)} />
          <Out label="Accrued interest" value={fmt(res.accrued, 4)} />
          <Out label="Dirty price" value={fmt(res.dirty, 4)} />
          <Out label="Current yield" value={`${fmt(res.currentYield * 100, 4)}%`} />
          <Out label="Macaulay duration" value={`${fmt(res.macaulay, 4)} yrs`} />
          <Out label="Modified duration" value={fmt(res.modified, 4)} tip="% price change per 1.00 change in yield ≈ −ModDur" />
          <Out label="Convexity" value={fmt(res.convexity, 4)} />
          <Out label="DV01" value={fmt(res.dv01, 5)} tip="Price change for a 1bp move in yield (per face)" />
        </div>
      )}
    </div>
  );
}

type Key = "n" | "rate" | "pv" | "pmt" | "fv";
function TVMCalc() {
  const [v, setV] = useState<Record<Key, string>>({ n: "360", rate: "6", pv: "300000", pmt: "", fv: "0" });
  const [solve, setSolve] = useState<Key>("pmt");
  const [ppy, setPpy] = useState("12");
  const [begin, setBegin] = useState(false);
  const p = Number(ppy) || 1;
  const result = useMemo(() => {
    const vals: any = { begin };
    for (const k of ["n", "rate", "pv", "pmt", "fv"] as Key[]) {
      if (k === solve) continue;
      const x = Number(v[k]);
      if (v[k] === "" || !isFinite(x)) return { err: `Enter ${k.toUpperCase()}` };
      vals[k] = k === "rate" ? x / 100 / p : x;
    }
    const r = solveTVM(vals, solve);
    if (r == null || !isFinite(r)) return { err: "No solution for these inputs" };
    return { r: solve === "rate" ? r * p * 100 : r };
  }, [v, solve, p, begin]);
  const labels: Record<Key, string> = { n: "N (periods)", rate: "I/Y (annual %)", pv: "PV", pmt: "PMT (per period)", fv: "FV" };
  return (
    <div>
      <div className="section-h">TIME VALUE OF MONEY</div>
      <div className="muted" style={{ marginBottom: 4 }}>Cash out negative, cash in positive. Pick the value to solve for.</div>
      {(["n", "rate", "pv", "pmt", "fv"] as Key[]).map((k) => (
        <label key={k} style={{ display: "flex", gap: 6, alignItems: "center", margin: "2px 0" }}>
          <input type="radio" checked={solve === k} onChange={() => setSolve(k)} />
          <span className="label" style={{ width: 150 }}>{labels[k]}</span>
          {solve === k ? (
            <span className="inp" style={{ width: 130, textAlign: "right", display: "inline-block", color: "var(--amber-bright)" }}>{"err" in result ? "N/A" : fmt(result.r, k === "n" ? 4 : k === "rate" ? 6 : 2)}</span>
          ) : (
            <input className="inp" style={{ width: 130, textAlign: "right" }} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} />
          )}
        </label>
      ))}
      <Num label="Periods per year" value={ppy} onChange={setPpy} tip="I/Y is divided by this to get the per-period rate" />
      <label style={{ display: "flex", gap: 6 }}>
        <input type="checkbox" checked={begin} onChange={(e) => setBegin(e.target.checked)} /> <span className="label">Payments at beginning of period (annuity due)</span>
      </label>
      {"err" in result && <div className="na">{result.err}</div>}
    </div>
  );
}

export default function CALC(_: FnProps) {
  return (
    <div className="pad grid-2" style={{ alignItems: "start" }}>
      <Bond />
      <TVMCalc />
      <div className="muted" style={{ gridColumn: "1 / -1" }}>All calculations run locally in your browser — no market data involved.</div>
    </div>
  );
}
