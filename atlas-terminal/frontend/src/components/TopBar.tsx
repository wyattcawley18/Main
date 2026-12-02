import { useEffect, useState } from "react";
import { useApi, useLiveStatus } from "../core/hooks";
import { cls, fmt, fmtPct, metaTip } from "../core/format";
import { useStore, type LayoutCount } from "../core/store";
import type { Meta, QuoteEntry } from "../core/types";
import { LayoutMenu } from "./LayoutMenu";
import { tzOption, usePrefs } from "../core/prefs";
import { Logo } from "./Logo";

interface StatusResp {
  markets: { code: string; city: string; tz: string; open: boolean; holidays_modelled: boolean }[];
  providers: Record<string, { light: string; last_error?: string; ok: number; errors: number; ok_at?: number; err_at?: number }>;
  configured: Record<string, boolean>;
  quota: Record<string, { used: number; limit: number }>;
  finnhub_ws: string;
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

function RecentMenu() {
  const [open, setOpen] = useState(false);
  const recent = useStore((s) => s.recent);
  const focused = useStore((s) => s.focused);
  const setTicker = useStore((s) => s.setTicker);
  return (
    <div style={{ position: "relative" }} onMouseLeave={() => setOpen(false)}>
      <button className="btn sm" onClick={() => setOpen((o) => !o)} data-tip="Recently used tickers — click to load one in the focused panel">RECENT ▾</button>
      {open && (
        <div className="suggest" style={{ right: 0, left: "auto", minWidth: 160 }}>
          {recent.length === 0 && <div className="muted" style={{ padding: "2px 6px" }}>No tickers yet</div>}
          {recent.map((t) => (
            <div key={t} className="suggest-row" onMouseDown={(e) => { e.preventDefault(); setTicker(focused, t); setOpen(false); }}>
              <span className="k">{t}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function TopBar({ appName, logo }: { appName: string; logo?: string | null }) {
  const tz = usePrefs((s) => s.prefs.timeZone);
  const now = useNow();
  const status = useApi<StatusResp>("/api/status", 20000);
  const tape = useApi<{ items: (QuoteEntry & { symbol: string; label: string })[] }>("/api/tape", 20000);
  const wsStatus = useLiveStatus();
  const count = useStore((s) => s.count);
  const setCount = useStore((s) => s.setCount);
  const setPalette = useStore((s) => s.setPalette);
  const setHelp = useStore((s) => s.setHelp);
  const run = useStore((s) => s.run);
  const focused = useStore((s) => s.focused);

  const local = (tz: string) => now.toLocaleTimeString("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit" });

  const items = tape.data?.items || [];
  const providers = status.data?.providers || {};
  const configured = status.data?.configured || {};
  const names = Array.from(new Set([...Object.keys(configured), ...Object.keys(providers)]));

  return (
    <div className="topbar">
      <div className="brand" data-tip={`${appName}\nPress F1 or type HELP for the function directory`}>
        <Logo src={logo} />
        {appName.toUpperCase()}
      </div>
      <div className="clocks">
        <span className="clock-main" data-tip={`${tz === "local" ? "Local time" : tz} — change in SET\n${now.toString()}`}>
          {now.toLocaleTimeString("en-GB", { timeZone: tzOption(tz) })}{tz !== "local" ? ` ${tz.split("/").pop()!.replace("_", " ")}` : ""}
        </span>
        {(status.data?.markets || []).map((m) => (
          <span
            key={m.code}
            className="mkt"
            data-tip={`${m.city} (${m.tz}) — regular session ${m.open ? "OPEN" : "CLOSED"}\n${m.holidays_modelled ? "Exchange holidays & early closes included" : "Weekday session hours only; local holidays not modelled"}`}
          >
            <span className={`dot ${m.open ? "green" : "red"}`} />
            {m.code} <b>{local(m.tz)}</b>
          </span>
        ))}
      </div>
      <div className="tape">
        {items.length > 0 ? (
          <div className="tape-track">
            {[...items, ...items].map((q, i) => (
              <span key={i} className="tape-item" data-tip={q.error ? `N/A — ${q.error.reason}` : metaTip(q.meta as Meta)} onClick={() => run(focused, `${q.symbol} CH`)}>
                <span className="lbl">{q.label}</span>
                {q.data ? (
                  <>
                    <span>{fmt(q.data.last, q.symbol.includes("=X") ? 4 : 2)}</span>
                    <span className={cls(q.data.change_pct)}>{fmtPct(q.data.change_pct)}</span>
                  </>
                ) : (
                  <span className="na">N/A</span>
                )}
              </span>
            ))}
          </div>
        ) : (
          <span className="muted" style={{ paddingLeft: 10 }}>
            {tape.error ? `Ticker tape unavailable — ${tape.error.message}` : "Loading tape…"}
          </span>
        )}
      </div>
      <div className="lights">
        {([1, 2, 4, 6] as LayoutCount[]).map((n) => (
          <button key={n} className={`btn sm ${count === n ? "on" : ""}`} onClick={() => setCount(n)} data-tip={`${n}-panel layout`}>
            {n}
          </button>
        ))}
        <RecentMenu />
        <LayoutMenu />
        <button className="btn sm" onClick={() => run(focused, "SET")} data-tip="Settings: theme, font size, density, startup layout, decimals, time zone, number format, aliases">SET</button>
        <button className="btn sm" onClick={() => setPalette(true)} data-tip="Command palette (Ctrl+K)">
          ⌘K
        </button>
        <button className="btn sm" onClick={() => setHelp(true)} data-tip="Help (F1)">
          ?
        </button>
        <span className="light" data-tip={`Live quote stream: ${wsStatus}\nFinnhub trade WebSocket: ${status.data?.finnhub_ws ?? "?"}`}>
          <span className={`dot ${wsStatus === "open" ? "green" : wsStatus === "connecting" ? "amber" : "red"}`} />
          LIVE
        </span>
        {names.map((n) => {
          const p = providers[n];
          const conf = configured[n];
          const light = !conf ? "grey" : p?.light || "grey";
          const q = status.data?.quota?.[n];
          const tip = [
            `${n}: ${!conf ? "no API key configured (.env)" : p ? `${p.ok} ok / ${p.errors} errors` : "not used yet"}`,
            p?.last_error ? `Last error: ${p.last_error}` : "",
            q ? `Daily quota: ${q.used}/${q.limit}` : "",
          ]
            .filter(Boolean)
            .join("\n");
          return (
            <span key={n} className="light" data-tip={tip}>
              <span className={`dot ${light}`} />
              {n.split(" ")[0].replace("Yahoo", "YF").toUpperCase().slice(0, 4)}
            </span>
          );
        })}
      </div>
    </div>
  );
}
