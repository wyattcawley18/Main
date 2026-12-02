import { useEffect, useState } from "react";
import { fmt, fmtPct } from "../core/format";

interface Fired {
  id: number;
  symbol: string;
  label: string;
  value: number;
  triggered_price: number | null;
  change_pct: number | null;
  meta?: { source?: string };
  note?: string | null;
  message?: string | null;
}

/** Shows triggered alerts as on-screen toasts and (if permitted) browser notifications. */
export function AlertToaster() {
  const [items, setItems] = useState<(Fired & { key: number })[]>([]);
  useEffect(() => {
    const on = (e: Event) => {
      const a = (e as CustomEvent).detail.alert as Fired;
      const text = a.message ? `${a.label} — ${a.message}` : `${a.symbol}: ${a.label} ${a.value} — last ${fmt(a.triggered_price)} (${fmtPct(a.change_pct)})`;
      setItems((x) => [...x, { ...a, key: Date.now() + Math.random() }].slice(-5));
      try {
        if (typeof Notification !== "undefined" && Notification.permission === "granted") new Notification(`${document.title} alert`, { body: `${text}${a.note ? `\n${a.note}` : ""}` });
      } catch {
        /* notifications unavailable */
      }
    };
    const onPaper = (e: Event) => {
      const f = (e as CustomEvent).detail as any;
      let label: string, text: string;
      if (f.margin_call) {
        label = "MARGIN CALL (SIMULATED)";
        text = `${f.account}: equity ${fmt(f.equity)} below maintenance ${fmt(f.maintenance)}`;
      } else if (f.rejected) {
        label = "ORDER REJECTED (SIMULATED)";
        text = `#${f.order_id} ${f.symbol}: ${f.reason}`;
      } else {
        label = "FILLED (SIMULATED)";
        text = `${String(f.side).replace(/_/g, " ").toUpperCase()} ${f.qty} ${f.symbol} @ ${fmt(f.price)} · ${f.account}${f.note ? ` · ${f.note}` : ""}`;
      }
      setItems((x) => [...x, { key: Date.now() + Math.random(), id: f.id ?? 0, symbol: f.symbol ?? "", label, value: NaN, triggered_price: null, change_pct: null, note: text, paper: true } as any].slice(-5));
      try {
        if (typeof Notification !== "undefined" && Notification.permission === "granted") new Notification(`${document.title}: ${label}`, { body: text });
      } catch {
        /* notifications unavailable */
      }
    };
    const onToast = (e: Event) => {
      const text = String((e as CustomEvent).detail);
      setItems((x) => [...x, { key: Date.now() + Math.random(), id: 0, symbol: "", label: "NOTICE", value: NaN, triggered_price: null, change_pct: null, note: text, paper: true } as any].slice(-5));
    };
    window.addEventListener("atlas-alert", on);
    window.addEventListener("atlas-paper", onPaper);
    window.addEventListener("atlas-toast", onToast);
    return () => {
      window.removeEventListener("atlas-alert", on);
      window.removeEventListener("atlas-paper", onPaper);
      window.removeEventListener("atlas-toast", onToast);
    };
  }, []);
  if (!items.length) return null;
  return (
    <div style={{ position: "fixed", right: 10, bottom: 10, zIndex: 300, display: "flex", flexDirection: "column", gap: 6 }}>
      {items.map((a) => (
        <div key={a.key} style={{ background: "var(--bg-2)", border: "1px solid var(--amber)", padding: "6px 10px", minWidth: 260, boxShadow: "0 4px 18px #000" }}>
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span className="label" style={{ fontWeight: 700 }}>{(a as any).paper ? `◆ ${a.label}` : `⚑ ALERT${a.symbol && !a.symbol.startsWith("*") ? ` · ${a.symbol}` : ""}`}</span>
            <button className="btn sm" onClick={() => setItems((x) => x.filter((y) => y.key !== a.key))}>×</button>
          </div>
          {!(a as any).paper && (a.message ? <div>{a.label}</div> : <div>{a.label} {a.value}</div>)}
          {!(a as any).paper && (a.message ? <div className="muted">{a.message}</div> : <div className="muted">last {fmt(a.triggered_price)} ({fmtPct(a.change_pct)}) · {a.meta?.source}</div>)}
          {a.note && <div className="muted">{a.note}</div>}
        </div>
      ))}
    </div>
  );
}
