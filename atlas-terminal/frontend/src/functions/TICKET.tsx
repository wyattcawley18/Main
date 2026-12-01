import { useEffect, useMemo, useRef, useState } from "react";
import { api, post, type ApiError } from "../core/api";
import { useApi, useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtChg, fmtPct, fmtTime, metaTip } from "../core/format";
import { useStore } from "../core/store";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface Account {
  id: number;
  name: string;
  account_type: string;
  cash: number;
}
interface Preview {
  qty: number | null;
  est_price: number | null;
  price_basis: string | null;
  commission: number | null;
  fees: number | null;
  est_total: number | null;
  buying_power: number | null;
  buying_power_after: number | null;
  equity: number | null;
  warnings: string[];
  errors: string[];
  session: string;
  quote: { last: number | null; last_time: string | null; last_source: string | null; bid: number | null; ask: number | null; ba_time: string | null; ba_source: string | null } | null;
}
interface Order {
  id: number;
  symbol: string;
  side: string;
  qty: number;
  order_type: string;
  status: string;
  reason: string;
  fill_price: number | null;
  role: string | null;
}

const SIDES = [
  ["buy", "BUY"],
  ["sell", "SELL"],
  ["sell_short", "SELL SHORT"],
  ["buy_to_cover", "BUY TO COVER"],
] as const;
const TYPES = [
  ["market", "MARKET"],
  ["limit", "LIMIT"],
  ["stop", "STOP"],
  ["stop_limit", "STOP LIMIT"],
  ["trailing_stop", "TRAILING STOP"],
] as const;

export function useAccounts() {
  const r = useApi<{ accounts: Account[] }>("/api/paper/accounts");
  return r;
}

export function rememberedAccount(): number | null {
  try {
    return Number(localStorage.getItem("atlas.paper.account")) || null;
  } catch {
    return null;
  }
}
export function rememberAccount(id: number) {
  try {
    localStorage.setItem("atlas.paper.account", String(id));
  } catch {
    /* ignore */
  }
}

export default function TICKET({ ticker, panel, args }: FnProps) {
  const accounts = useAccounts();
  const [aid, setAid] = useState<number | null>(rememberedAccount());
  const acct = accounts.data?.accounts.find((a) => a.id === aid) || accounts.data?.accounts[0];
  const [side, setSide] = useState<string>(args.includes("SELL") ? "sell" : args.includes("SHORT") ? "sell_short" : args.includes("COVER") ? "buy_to_cover" : "buy");
  const [type, setType] = useState("market");
  const [sizing, setSizing] = useState<"qty" | "amount">("qty");
  const [qty, setQty] = useState("1");
  const [amount, setAmount] = useState("");
  const [limit, setLimit] = useState("");
  const [stop, setStop] = useState("");
  const [trailMode, setTrailMode] = useState<"amount" | "percent">("percent");
  const [trail, setTrail] = useState("2");
  const [tif, setTif] = useState("DAY");
  const [ext, setExt] = useState(false);
  const [bracket, setBracket] = useState(false);
  const [tp, setTp] = useState("");
  const [sl, setSl] = useState("");
  const [pv, setPv] = useState<Preview | null>(null);
  const [pvErr, setPvErr] = useState<string | null>(null);
  const [result, setResult] = useState<Order | null>(null);
  const [submitErr, setSubmitErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = useStore((s) => s.run);
  const live = useLiveQuotes(ticker ? [ticker] : []);
  const timer = useRef<number | undefined>(undefined);
  const q = ticker ? live[ticker] : undefined;

  useEffect(() => {
    if (acct) rememberAccount(acct.id);
  }, [acct]);

  const body = useMemo(() => {
    if (!ticker) return null;
    const b: Record<string, unknown> = { symbol: ticker, side, order_type: type, tif, extended: ext && type === "limit" };
    if (sizing === "qty") b.qty = Number(qty) || null;
    else b.amount = Number(amount) || null;
    if (type === "limit" || type === "stop_limit") b.limit_price = Number(limit) || null;
    if (type === "stop" || type === "stop_limit") b.stop_price = Number(stop) || null;
    if (type === "trailing_stop") b[trailMode === "amount" ? "trail_amount" : "trail_percent"] = Number(trail) || null;
    if (bracket && (side === "buy" || side === "sell_short")) b.bracket = { take_profit: Number(tp) || null, stop_loss: Number(sl) || null };
    return b;
  }, [ticker, side, type, tif, ext, sizing, qty, amount, limit, stop, trailMode, trail, bracket, tp, sl]);

  // live preview (debounced)
  useEffect(() => {
    if (!acct || !body) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      post<Preview>(`/api/paper/accounts/${acct.id}/preview`, body)
        .then((p) => {
          setPv(p);
          setPvErr(null);
        })
        .catch((e: ApiError) => {
          setPv(null);
          setPvErr(e.message);
        });
    }, 350);
    return () => window.clearTimeout(timer.current);
  }, [acct, body]);

  if (!ticker) return null;
  if (accounts.loading && !accounts.data) return <div className="loading">Loading paper accounts</div>;

  const submit = async () => {
    if (!acct || !body) return;
    setBusy(true);
    setSubmitErr(null);
    try {
      const o = await post<Order>(`/api/paper/accounts/${acct.id}/orders`, body);
      setResult(o);
    } catch (e: any) {
      setSubmitErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const qt = pv?.quote;
  const spreadPct = qt?.bid && qt?.ask ? ((qt.ask - qt.bid) / ((qt.ask + qt.bid) / 2)) * 100 : null;
  const canSubmit = !!pv && pv.errors.length === 0 && !pvErr && !busy;
  const sideColor = side === "buy" || side === "buy_to_cover" ? "var(--up)" : "var(--down)";

  return (
    <div
      className="pad"
      onKeyDown={(e) => {
        if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && canSubmit) submit();
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span className="tag stale" style={{ fontSize: 11 }} data-tip="Paper trading: orders are filled by the simulator against real quotes; no real money or broker involved">
          SIMULATED
        </span>
        <span className="label" style={{ fontSize: 15, fontWeight: 700 }}>{ticker}</span>
        {q?.data ? (
          <span data-tip={metaTip(q.meta)}>
            <span className="label">{fmt(q.data.last)}</span> <span className={cls(q.data.change)}>{fmtChg(q.data.change)} ({fmtPct(q.data.change_pct)})</span> <Fresh meta={q.meta} />
          </span>
        ) : (
          <span className="muted">waiting for quote…</span>
        )}
        <span style={{ marginLeft: "auto" }} className="muted">account</span>
        <select className="inp" value={acct?.id ?? ""} onChange={(e) => setAid(Number(e.target.value))}>
          {accounts.data?.accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({a.account_type})
            </option>
          ))}
        </select>
        <button className="btn sm" onClick={() => run(panel, "PAPER")}>OPEN PAPER</button>
      </div>

      <div style={{ display: "flex", gap: 14, margin: "4px 0", flexWrap: "wrap" }} data-tip={qt ? `Last: ${qt.last_source} @ ${fmtTime(qt.last_time, true)}\nBid/ask: ${qt.ba_source ?? "N/A"} @ ${fmtTime(qt.ba_time, true)}\nYahoo bid/ask may be a single venue, not the NBBO` : undefined}>
        <span>BID <b className="label">{qt?.bid ? fmt(qt.bid) : "N/A"}</b></span>
        <span>ASK <b className="label">{qt?.ask ? fmt(qt.ask) : "N/A"}</b></span>
        <span>LAST <b className="label">{qt?.last != null ? fmt(qt.last) : "N/A"}</b></span>
        <span className="muted">spread {spreadPct == null ? "N/A" : `${fmt(spreadPct, 2)}%`}</span>
        <span className="muted">session: {pv?.session ?? "…"}</span>
      </div>

      <div className="section-h">ORDER</div>
      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", margin: "3px 0" }}>
        {SIDES.map(([k, l]) => (
          <button key={k} className={`btn ${side === k ? "on" : ""}`} style={side === k ? { background: sideColor, borderColor: sideColor } : undefined} onClick={() => setSide(k)}>
            {l}
          </button>
        ))}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "140px 1fr", gap: "4px 10px", alignItems: "center", maxWidth: 560 }}>
        <span className="label">Order type</span>
        <span style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
          {TYPES.map(([k, l]) => (
            <button key={k} className={`btn sm ${type === k ? "on" : ""}`} onClick={() => setType(k)}>{l}</button>
          ))}
        </span>
        <span className="label">Size</span>
        <span style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <button className={`btn sm ${sizing === "qty" ? "on" : ""}`} onClick={() => setSizing("qty")}>SHARES</button>
          <button className={`btn sm ${sizing === "amount" ? "on" : ""}`} onClick={() => setSizing("amount")} data-tip="Converted to whole shares at the current price">$ AMOUNT</button>
          {sizing === "qty" ? (
            <input className="inp" style={{ width: 90 }} value={qty} onChange={(e) => setQty(e.target.value)} />
          ) : (
            <input className="inp" style={{ width: 110 }} placeholder="$" value={amount} onChange={(e) => setAmount(e.target.value)} />
          )}
          {sizing === "amount" && pv?.qty ? <span className="muted">= {pv.qty} shares</span> : null}
        </span>
        {(type === "limit" || type === "stop_limit") && (
          <>
            <span className="label">Limit price</span>
            <input className="inp" style={{ width: 110 }} value={limit} onChange={(e) => setLimit(e.target.value)} />
          </>
        )}
        {(type === "stop" || type === "stop_limit") && (
          <>
            <span className="label">Stop price</span>
            <input className="inp" style={{ width: 110 }} value={stop} onChange={(e) => setStop(e.target.value)} />
          </>
        )}
        {type === "trailing_stop" && (
          <>
            <span className="label">Trail</span>
            <span style={{ display: "flex", gap: 4 }}>
              <button className={`btn sm ${trailMode === "percent" ? "on" : ""}`} onClick={() => setTrailMode("percent")}>%</button>
              <button className={`btn sm ${trailMode === "amount" ? "on" : ""}`} onClick={() => setTrailMode("amount")}>$</button>
              <input className="inp" style={{ width: 80 }} value={trail} onChange={(e) => setTrail(e.target.value)} />
            </span>
          </>
        )}
        <span className="label">Time in force</span>
        <span style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <button className={`btn sm ${tif === "DAY" ? "on" : ""}`} onClick={() => setTif("DAY")} data-tip="Expires at the end of the session">DAY</button>
          <button className={`btn sm ${tif === "GTC" ? "on" : ""}`} onClick={() => setTif("GTC")} data-tip="Good 'til cancelled">GTC</button>
          <label style={{ marginLeft: 10, opacity: type === "limit" ? 1 : 0.4 }} data-tip="Extended hours (04:00–09:30, 16:00–20:00 ET): limit orders only, against pre/post-market prices">
            <input type="checkbox" disabled={type !== "limit"} checked={ext && type === "limit"} onChange={(e) => setExt(e.target.checked)} /> extended hours
          </label>
        </span>
        {(side === "buy" || side === "sell_short") && (
          <>
            <span className="label">Bracket (OCO)</span>
            <span style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <input type="checkbox" checked={bracket} onChange={(e) => setBracket(e.target.checked)} />
              {bracket && (
                <>
                  <span className="muted">take-profit</span>
                  <input className="inp" style={{ width: 80 }} value={tp} onChange={(e) => setTp(e.target.value)} />
                  <span className="muted">stop-loss</span>
                  <input className="inp" style={{ width: 80 }} value={sl} onChange={(e) => setSl(e.target.value)} />
                  <span className="muted" data-tip="Both exit orders activate when the entry fills (GTC); when one fills the other is cancelled">ⓘ</span>
                </>
              )}
            </span>
          </>
        )}
      </div>

      <div className="section-h">PREVIEW</div>
      {pvErr && <div className="err">{pvErr}</div>}
      {pv && (
        <div className="kv" style={{ maxWidth: 560 }}>
          <span className="k">Shares</span>
          <span className="v label">{pv.qty ?? "N/A"}</span>
          <span className="k">Est. price</span>
          <span className="v" data-tip={pv.price_basis ?? ""}>{pv.est_price == null ? "N/A" : fmt(pv.est_price)} <span className="muted">({pv.price_basis})</span></span>
          <span className="k">Commission / fees</span>
          <span className="v">{fmt(pv.commission ?? 0)} / {fmt(pv.fees ?? 0)}</span>
          <span className="k">Est. total {side === "buy" || side === "buy_to_cover" ? "cost" : "proceeds"}</span>
          <span className="v label">{pv.est_total == null ? "N/A" : fmt(Math.abs(pv.est_total))}</span>
          <span className="k">Buying power</span>
          <span className="v">{pv.buying_power == null ? "N/A" : fmt(pv.buying_power)} → {pv.buying_power_after == null ? "—" : <span className={pv.buying_power_after < 0 ? "down" : ""}>{fmt(pv.buying_power_after)}</span>}</span>
        </div>
      )}
      {pv?.warnings.map((w, i) => (
        <div key={i} style={{ color: "var(--amber)" }}>⚠ {w}</div>
      ))}
      {pv?.errors.map((w, i) => (
        <div key={i} className="down">✖ {w}</div>
      ))}
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8 }}>
        <button className="btn" style={{ height: 26, padding: "0 14px", background: canSubmit ? sideColor : undefined, color: canSubmit ? "#000" : undefined, fontWeight: 700 }} disabled={!canSubmit} onClick={submit}>
          {busy ? "PLACING…" : `PLACE SIMULATED ${SIDES.find((s) => s[0] === side)?.[1]} ORDER`}
        </button>
        <span className="muted">Ctrl+Enter</span>
      </div>
      {submitErr && <div className="err">{submitErr}</div>}
      {result && (
        <div style={{ marginTop: 6, border: "1px solid var(--line-2)", padding: 6 }}>
          <span className="label">Order #{result.id}:</span>{" "}
          <b className={result.status === "filled" ? "up" : result.status === "rejected" ? "down" : ""}>{result.status.toUpperCase()}</b>
          {result.fill_price != null && <> @ {fmt(result.fill_price)}</>}
          <span className="muted"> — {result.reason}</span>
        </div>
      )}
      <PositionAndOrders aid={acct?.id} symbol={ticker} />
      <div className="muted" style={{ marginTop: 8 }}>
        Fills only on real, fresh quotes (≤ 2 min old): market orders at ask/bid (or last if no bid/ask, flagged). No partial fills; immediate settlement.
      </div>
    </div>
  );
}

function PositionAndOrders({ aid, symbol }: { aid?: number; symbol: string }) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const on = () => setTick((t) => t + 1);
    window.addEventListener("atlas-paper", on);
    return () => window.removeEventListener("atlas-paper", on);
  }, []);
  const v = useApi<any>(aid ? `/api/paper/accounts/${aid}?t=${tick}` : null, 5000);
  if (!v.data) return null;
  const pos = v.data.positions.find((p: any) => p.symbol === symbol);
  const working = v.data.working.filter((o: any) => o.symbol === symbol);
  return (
    <div style={{ marginTop: 8 }}>
      <div className="section-h">{symbol} IN {v.data.account.name.toUpperCase()}</div>
      <div>
        Position: {pos ? <><b className="label">{pos.qty}</b> @ {fmt(pos.avg_cost)} · unrealized <span className={cls(pos.unrealized)}>{fmtChg(pos.unrealized)}</span></> : <span className="muted">none</span>}
      </div>
      {working.map((o: any) => (
        <div key={o.id} className="muted" style={{ display: "flex", gap: 8, alignItems: "center" }}>
          #{o.id} {o.side.replace("_", " ").toUpperCase()} {o.qty} {o.order_type.replace("_", " ")} {o.limit_price ? `lim ${o.limit_price}` : ""} {o.stop_price ? `stop ${o.stop_price}` : ""} · {o.status} · {o.reason}
          {(o.status === "working" || o.status === "pending_parent") && (
            <button className="btn sm" onClick={async () => { await api(`/api/paper/orders/${o.id}`, { method: "DELETE" }); v.reload(); }}>CANCEL</button>
          )}
        </div>
      ))}
    </div>
  );
}
