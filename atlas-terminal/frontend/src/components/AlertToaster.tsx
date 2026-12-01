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
}

/** Shows triggered alerts as on-screen toasts and (if permitted) browser notifications. */
export function AlertToaster() {
  const [items, setItems] = useState<(Fired & { key: number })[]>([]);
  useEffect(() => {
    const on = (e: Event) => {
      const a = (e as CustomEvent).detail.alert as Fired;
      const text = `${a.symbol}: ${a.label} ${a.value} — last ${fmt(a.triggered_price)} (${fmtPct(a.change_pct)})`;
      setItems((x) => [...x, { ...a, key: Date.now() + Math.random() }].slice(-5));
      try {
        if (typeof Notification !== "undefined" && Notification.permission === "granted") new Notification(`${document.title} alert`, { body: `${text}${a.note ? `\n${a.note}` : ""}` });
      } catch {
        /* notifications unavailable */
      }
    };
    window.addEventListener("atlas-alert", on);
    return () => window.removeEventListener("atlas-alert", on);
  }, []);
  if (!items.length) return null;
  return (
    <div style={{ position: "fixed", right: 10, bottom: 10, zIndex: 300, display: "flex", flexDirection: "column", gap: 6 }}>
      {items.map((a) => (
        <div key={a.key} style={{ background: "var(--bg-2)", border: "1px solid var(--amber)", padding: "6px 10px", minWidth: 260, boxShadow: "0 4px 18px #000" }}>
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span className="label" style={{ fontWeight: 700 }}>⚑ ALERT · {a.symbol}</span>
            <button className="btn sm" onClick={() => setItems((x) => x.filter((y) => y.key !== a.key))}>×</button>
          </div>
          <div>{a.label} {a.value}</div>
          <div className="muted">last {fmt(a.triggered_price)} ({fmtPct(a.change_pct)}) · {a.meta?.source}</div>
          {a.note && <div className="muted">{a.note}</div>}
        </div>
      ))}
    </div>
  );
}
