import { useEffect, useState } from "react";
import { post } from "../core/api";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtChg, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { useStore } from "../core/store";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import { PayoffChart } from "../components/PayoffChart";
import { rememberedAccount, useAccounts } from "./TICKET";
import type { FnProps } from ".";

type Kind = "call" | "put" | "stock";
interface Leg { kind: Kind; side: "buy" | "sell"; qty: number; strike: number | null; expiry: string | null }
interface PricedLeg extends Leg { bid: number | null; ask: number | null; last: number | null; iv: number | null; contract: string; price: number | null; price_basis: string; oi?: number | null }
interface Analysis {
  error?: string;
  spot: number;
  spot_meta: Meta | null;
  chain_meta: Meta;
  model: { r: number; r_source: string; q: number; q_source: string };
  legs: PricedLeg[];
  labels: string[];
  single_expiry: boolean;
  net?: number;
  net_kind?: string;
  grid?: number[];
  today?: number[] | null;
  today_na?: string | null;
  expiry_curve?: number[] | null;
  max_profit?: number | null;
  max_profit_unlimited?: boolean;
  max_loss?: number | null;
  max_loss_unlimited?: boolean;
  breakevens?: number[] | null;
  pop?: number | null;
  pop_inputs?: { sigma: number; sigma_from: string; T_years: number; r: number; q: number };
  pop_na?: string;
  greeks?: { delta: number; gamma: number; theta: number; vega: number; rho: number } | null;
  multi_expiry_note?: string;
  notes?: string[];
}
interface Chain { expiration: string; expirations: string[]; spot: number | null; rows: { strike: number; call: any; put: any }[] }
interface Preview { natural: number | null; mid: number | null; est_cost: number | null; commission: number; requirement_before: number; requirement_after: number; requirement_detail?: string; warnings: string[]; errors: string[]; legs: any[] }

const TEMPLATES: [string, string][] = [
  ["long_call", "Long call"], ["long_put", "Long put"], ["covered_call", "Covered call"], ["cash_secured_put", "Cash-secured put"],
  ["bull_call_spread", "Bull call spread"], ["bear_put_spread", "Bear put spread"], ["bull_put_spread", "Bull put spread (credit)"],
  ["bear_call_spread", "Bear call spread (credit)"], ["straddle", "Straddle"], ["strangle", "Strangle"], ["iron_condor", "Iron condor"],
  ["butterfly", "Call butterfly"], ["calendar", "Call calendar"],
];
const money = (v: number | null | undefined) => (v == null ? "N/A" : `$${fmt(v)}`);

export default function STRAT({ ticker, panel }: FnProps) {
  const base = useApi<Chain>(ticker ? `/api/opt/${encodeURIComponent(ticker)}` : null);
  const [legs, setLegs] = useState<Leg[]>([]);
  const [mode, setMode] = useState<"mid" | "natural">("mid");
  const [tpl, setTpl] = useState("iron_condor");
  const [width, setWidth] = useState(2);
  const [exp1, setExp1] = useState<string>("");
  const [exp2, setExp2] = useState<string>("");
  const [res, setRes] = useState<Analysis | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const exps = base.data?.expirations ?? [];
  useEffect(() => {
    setLegs([]);
    setRes(null);
    setErr(null);
  }, [ticker]);
  useEffect(() => {
    if (exps.length && !exps.includes(exp1)) {
      const d = new Date(Date.now() + 21 * 86400e3).toISOString().slice(0, 10);
      const e1 = exps.find((e) => e >= d) ?? exps[0];
      setExp1(e1);
      setExp2(exps.find((e) => e > e1 && e >= new Date(Date.parse(e1) + 25 * 86400e3).toISOString().slice(0, 10)) ?? exps[exps.length - 1]);
    }
  }, [exps.join(",")]);
  useEffect(() => {
    if (!ticker || !legs.length || legs.some((l) => l.kind !== "stock" && (!l.expiry || l.strike == null))) {
      setRes(null);
      return;
    }
    let live = true;
    setBusy(true);
    const t = setTimeout(async () => {
      try {
        const r = await post<Analysis>("/api/strat/analyze", { symbol: ticker, legs, mode });
        if (live) { setRes(r); setErr(null); }
      } catch (e: any) {
        if (live) { setErr(e.message); setRes(null); }
      } finally {
        if (live) setBusy(false);
      }
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [ticker, JSON.stringify(legs), mode]);

  if (!ticker) return null;
  if (base.loading && !base.data) return <Loading what={`${ticker} option chain`} />;
  if (base.error && !base.data) return <ErrorBox error={base.error} what={`${ticker} options`} />;
  if (!base.data) return null;

  const apply = async () => {
    try {
      const r = await post<{ legs: Leg[] }>("/api/strat/template", { symbol: ticker, name: tpl, expiry: exp1, expiry2: exp2, width });
      setLegs(r.legs);
      setErr(null);
    } catch (e: any) {
      setErr(e.message);
    }
  };
  const upd = (i: number, ch: Partial<Leg>) => setLegs((ls) => ls.map((l, j) => (j === i ? { ...l, ...ch } : l)));
  const atm = () => base.data!.spot ?? 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <span className="tag stale" data-tip="Strategy payoffs are SIMULATED: models of what could happen, built from real (delayed) quotes. Nothing is traded here.">SIMULATED</span>
        <select className="inp" value={tpl} onChange={(e) => setTpl(e.target.value)}>
          {TEMPLATES.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
        </select>
        <span className="muted">exp</span>
        <select className="inp" value={exp1} onChange={(e) => setExp1(e.target.value)}>{exps.map((e) => <option key={e}>{e}</option>)}</select>
        {tpl === "calendar" && (
          <>
            <span className="muted">far</span>
            <select className="inp" value={exp2} onChange={(e) => setExp2(e.target.value)}>{exps.filter((e) => e > exp1).map((e) => <option key={e}>{e}</option>)}</select>
          </>
        )}
        <span className="muted" data-tip="Distance between strikes, in listed strike steps">width</span>
        <input className="inp" style={{ width: 40 }} type="number" min={1} max={20} value={width} onChange={(e) => setWidth(Math.max(1, Number(e.target.value) || 1))} />
        <button className="btn sm" onClick={apply}>APPLY TEMPLATE</button>
        <span className="muted">|</span>
        <button className="btn sm" onClick={() => setLegs((l) => [...l, { kind: "call", side: "buy", qty: 1, strike: null, expiry: exp1 }])}>+ CALL</button>
        <button className="btn sm" onClick={() => setLegs((l) => [...l, { kind: "put", side: "buy", qty: 1, strike: null, expiry: exp1 }])}>+ PUT</button>
        <button className="btn sm" onClick={() => setLegs((l) => [...l, { kind: "stock", side: "buy", qty: 100, strike: null, expiry: null }])}>+ STOCK</button>
        <button className="btn sm" onClick={() => setLegs([])}>CLEAR</button>
        <span style={{ marginLeft: "auto" }} />
        <span className="muted">entry</span>
        {(["mid", "natural"] as const).map((m) => (
          <button key={m} className={`btn sm ${mode === m ? "on" : ""}`} onClick={() => setMode(m)}
            data-tip={m === "mid" ? "(bid + ask) ÷ 2 for each leg" : "buy at the ask, sell at the bid (what a market order pays)"}>{m.toUpperCase()}</button>
        ))}
      </div>
      <div style={{ flex: 1, minHeight: 0, overflow: "auto" }} className="pad">
        {err && <div className="err">{err}</div>}
        {!legs.length ? (
          <div className="empty">Pick a template and press APPLY, or add legs with + CALL / + PUT / + STOCK. Prices always come from the live chain (delayed ≥15 min).</div>
        ) : (
          <table className="legs-table">
            <thead>
              <tr><th>Side</th><th>Qty</th><th>Type</th><th>Expiration</th><th>Strike</th><th className="num">Bid</th><th className="num">Ask</th><th className="num">Used</th><th className="num">IV</th><th /></tr>
            </thead>
            <tbody>
              {legs.map((l, i) => {
                const p = res?.legs?.[i];
                return (
                  <tr key={i}>
                    <td><button className={`btn sm ${l.side === "buy" ? "up" : "down"}`} onClick={() => upd(i, { side: l.side === "buy" ? "sell" : "buy" })}>{l.side.toUpperCase()}</button></td>
                    <td><input className="inp" style={{ width: 52 }} type="number" min={1} value={l.qty} onChange={(e) => upd(i, { qty: Math.max(1, Math.floor(Number(e.target.value) || 1)) })} /></td>
                    <td>
                      <select className="inp" value={l.kind} onChange={(e) => {
                        const k = e.target.value as Kind;
                        upd(i, k === "stock" ? { kind: k, strike: null, expiry: null, qty: 100 } : { kind: k, expiry: l.expiry ?? exp1, qty: l.kind === "stock" ? 1 : l.qty });
                      }}>
                        <option value="call">CALL</option><option value="put">PUT</option><option value="stock">STOCK</option>
                      </select>
                    </td>
                    <td>{l.kind === "stock" ? <span className="muted">—</span> : (
                      <select className="inp" value={l.expiry ?? ""} onChange={(e) => upd(i, { expiry: e.target.value, strike: null })}>
                        {exps.map((e) => <option key={e}>{e}</option>)}
                      </select>)}
                    </td>
                    <td>{l.kind === "stock" ? <span className="muted">shares</span> : <StrikePick symbol={ticker} leg={l} spot={atm()} onPick={(k) => upd(i, { strike: k })} />}</td>
                    <td className="num">{p ? fmt(p.bid) : ""}</td>
                    <td className="num">{p ? fmt(p.ask) : ""}</td>
                    <td className="num" data-tip={p ? `${p.price_basis}${p.contract ? ` · ${p.contract}` : ""}${p.oi != null ? ` · OI ${p.oi}` : ""}` : ""}>{p ? (p.price == null ? <span className="na">N/A</span> : fmt(p.price)) : ""}</td>
                    <td className="num">{p?.iv ? `${fmt(p.iv * 100, 1)}%` : ""}</td>
                    <td><button className="btn sm" onClick={() => setLegs((ls) => ls.filter((_, j) => j !== i))}>×</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {busy && !res && <Loading what="strategy" />}
        {res && <Results r={res} symbol={ticker} panel={panel} legs={legs} />}
      </div>
    </div>
  );
}

function StrikePick({ symbol, leg, spot, onPick }: { symbol: string; leg: Leg; spot: number; onPick: (k: number) => void }) {
  const ch = useApi<Chain>(leg.expiry ? `/api/opt/${encodeURIComponent(symbol)}?exp=${leg.expiry}` : null);
  const strikes = (ch.data?.rows ?? []).filter((r) => (leg.kind === "call" ? r.call : r.put)).map((r) => r.strike);
  useEffect(() => {
    if (leg.strike == null && strikes.length) {
      onPick(strikes.reduce((b, k) => (Math.abs(k - spot) < Math.abs(b - spot) ? k : b), strikes[0]));
    }
  }, [strikes.length, leg.strike]);
  if (ch.loading && !ch.data) return <span className="muted">…</span>;
  return (
    <select className="inp" value={leg.strike ?? ""} onChange={(e) => onPick(Number(e.target.value))}>
      {strikes.map((k) => <option key={k} value={k}>{k}{Math.abs(k - spot) < 1e-9 ? " ATM" : ""}</option>)}
    </select>
  );
}

function Results({ r, symbol, panel, legs }: { r: Analysis; symbol: string; panel: number; legs: Leg[] }) {
  if (r.error) return <div className="na pad">N/A — {r.error}</div>;
  const g = r.greeks;
  const statTip = "computed from the expiration payoff (exact, piecewise linear) at the entry prices shown";
  return (
    <div style={{ marginTop: 6 }}>
      <div style={{ display: "flex", gap: 18, flexWrap: "wrap", alignItems: "baseline" }}>
        <span data-tip="Σ (buy +, sell −) × qty × multiplier × entry price (computed)">
          <span className="muted">NET </span>
          <b className={r.net_kind === "credit" ? "up" : "label"} style={{ fontSize: 16 }}>{money(Math.abs(r.net ?? 0))} {r.net_kind?.toUpperCase()}</b>
        </span>
        {r.single_expiry ? (
          <>
            <span data-tip={statTip}><span className="muted">MAX PROFIT </span><b className="up">{r.max_profit_unlimited ? "UNLIMITED" : money(r.max_profit)}</b></span>
            <span data-tip={statTip}><span className="muted">MAX LOSS </span><b className="down">{r.max_loss_unlimited ? "UNLIMITED" : money(r.max_loss)}</b></span>
            <span data-tip={statTip}><span className="muted">BREAKEVEN </span><b className="label">{r.breakevens?.length ? r.breakevens.map((b) => fmt(b)).join(" / ") : "none"}</b></span>
            <span data-tip={r.pop_inputs ? `Lognormal model: σ = ${fmt(r.pop_inputs.sigma * 100, 1)}% (IV of ${r.pop_inputs.sigma_from}), T = ${fmt(r.pop_inputs.T_years * 365, 1)} days, r = ${fmt(r.pop_inputs.r * 100)}%, q = ${fmt(r.pop_inputs.q * 100)}%.\nA model estimate, not a forecast.` : r.pop_na}>
              <span className="muted">PROB. OF PROFIT (MODEL) </span><b className="label">{r.pop == null ? "N/A" : `${fmt(r.pop * 100, 1)}%`}</b>
            </span>
          </>
        ) : (
          <span className="warn">{r.multi_expiry_note}</span>
        )}
        <span style={{ marginLeft: "auto" }}>spot {fmt(r.spot)} <Fresh meta={r.chain_meta} /></span>
      </div>
      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 3 }} data-tip={`Net Greeks: Black-Scholes-Merton per leg with its own IV × qty × multiplier (computed).\nr = ${fmt(r.model.r * 100)}% (${r.model.r_source})\nq = ${fmt(r.model.q * 100)}% (${r.model.q_source})`}>
        {g ? (["delta", "gamma", "theta", "vega", "rho"] as const).map((k) => (
          <span key={k}><span className="muted">{k.toUpperCase()} </span><span className={cls(g[k])}>{fmt(g[k], 2)}</span></span>
        )) : <span className="na">Greeks N/A — a leg has no usable implied volatility</span>}
        <span className="muted">(per position; theta per day, vega per vol point)</span>
      </div>
      {r.grid && (
        <PayoffChart grid={r.grid} expiry={r.expiry_curve ?? null} today={r.today ?? null} spot={r.spot} breakevens={r.breakevens ?? null} />
      )}
      {r.today_na && <div className="na">Today curve N/A — {r.today_na}</div>}
      <div className="muted" style={{ fontSize: 10 }}>{(r.notes ?? []).join(" ")}</div>
      <SendToPaper symbol={symbol} legs={legs} r={r} panel={panel} />
    </div>
  );
}

function SendToPaper({ symbol, legs, r, panel }: { symbol: string; legs: Leg[]; r: Analysis; panel: number }) {
  const accounts = useAccounts();
  const [aid, setAid] = useState<number | null>(rememberedAccount());
  const acct = accounts.data?.accounts.find((a) => a.id === aid) || accounts.data?.accounts[0];
  const [qty, setQty] = useState(1);
  const [type, setType] = useState<"limit" | "market">("limit");
  const per = (r.net ?? 0) / 100;
  const [limit, setLimit] = useState<string>(per.toFixed(2));
  const [tif, setTif] = useState<"DAY" | "GTC">("DAY");
  const [pv, setPv] = useState<Preview | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const run = useStore((s) => s.run);
  useEffect(() => { setLimit(((r.net ?? 0) / 100).toFixed(2)); setPv(null); }, [r.net]);
  const body = { underlying: symbol, quantity: qty, order_type: type, limit_net: type === "limit" ? Number(limit) : null, tif, strategy: r.labels.join(" / ").slice(0, 60),
    legs: legs.map((l) => ({ kind: l.kind, side: l.side, ratio: l.qty, strike: l.strike, expiry: l.expiry })) };
  if (!acct) return null;
  return (
    <div style={{ marginTop: 8, borderTop: "1px solid var(--line)", paddingTop: 4 }}>
      <div className="toolbar" style={{ position: "static", padding: 0 }}>
        <span className="tag stale">SIMULATED</span>
        <span className="label">SEND TO PAPER</span>
        <select className="inp" value={acct.id} onChange={(e) => setAid(Number(e.target.value))}>
          {accounts.data!.accounts.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.account_type})</option>)}
        </select>
        <span className="muted">× qty</span>
        <input className="inp" style={{ width: 48 }} type="number" min={1} value={qty} onChange={(e) => setQty(Math.max(1, Math.floor(Number(e.target.value) || 1)))} />
        <select className="inp" value={type} onChange={(e) => setType(e.target.value as any)}><option value="limit">LIMIT</option><option value="market">MARKET</option></select>
        {type === "limit" && (
          <span data-tip="Net price per share for one combo: + = debit you pay, − = credit you receive. Fills only when the natural price (buy at ask, sell at bid) reaches it.">
            <span className="muted">net </span><input className="inp" style={{ width: 70 }} value={limit} onChange={(e) => setLimit(e.target.value)} />
          </span>
        )}
        <select className="inp" value={tif} onChange={(e) => setTif(e.target.value as any)}><option>DAY</option><option>GTC</option></select>
        <button className="btn sm" onClick={async () => { try { setPv(await post<Preview>(`/api/paper/accounts/${acct.id}/combo/preview`, body)); setMsg(null); } catch (e: any) { setMsg(e.message); } }}>PREVIEW</button>
        {pv && !pv.errors.length && (
          <button className="btn sm on" onClick={async () => {
            try {
              const o = await post<{ id: number; status: string; reason: string }>(`/api/paper/accounts/${acct.id}/combos`, body);
              setMsg(`Combo #${o.id} ${o.status}: ${o.reason}`);
              setPv(null);
            } catch (e: any) { setMsg(e.message); }
          }}>PLACE SIMULATED ORDER</button>
        )}
        <button className="btn sm" onClick={() => run(panel, "PAPER")}>OPEN PAPER</button>
      </div>
      {pv && (
        <div style={{ marginTop: 3 }}>
          <div>
            natural <b>{pv.natural == null ? "N/A" : fmtChg(pv.natural)}</b> · mid <b>{pv.mid == null ? "N/A" : fmtChg(pv.mid)}</b> per share ·
            est. {pv.est_cost == null ? "N/A" : pv.est_cost >= 0 ? `cost ${money(pv.est_cost)}` : `credit ${money(-pv.est_cost)}`} · commission {money(pv.commission)} ·
            requirement {money(pv.requirement_before)} → <b>{money(pv.requirement_after)}</b>{pv.requirement_detail ? <span className="muted"> ({pv.requirement_detail})</span> : null}
          </div>
          {pv.errors.map((e) => <div key={e} className="err" style={{ padding: 0 }}>✖ {e}</div>)}
          {pv.warnings.map((w) => <div key={w} className="warn">⚠ {w}</div>)}
        </div>
      )}
      {msg && <div className="muted">{msg}</div>}
      <div className="muted" style={{ fontSize: 10 }} data-tip={metaTip(r.chain_meta)}>
        Paper combos fill all-or-none at each leg's natural price, only in the regular session, only from option quotes refreshed within 2 minutes (the free feed is delayed ≥15 min).
      </div>
    </div>
  );
}
