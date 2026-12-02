import { useEffect, useRef, useState } from "react";
import { api, put } from "../core/api";
import { useApi } from "../core/hooks";
import { FUNCTIONS } from "../core/functions";
import { fmt, fmtTime } from "../core/format";
import {
  aliasError, applyPrefs, DEFAULT_PREFS, NUMBER_FORMATS, THEMES, TIME_ZONES, usePrefs,
  type Alias, type Density, type NumberFormat, type Prefs, type Theme,
} from "../core/prefs";
import { useStore } from "../core/store";
import type { FnProps } from ".";

const CODES = new Set(FUNCTIONS.map((f) => f.code));
const SWATCH: Record<Theme, [string, string, string]> = {
  amber: ["#000000", "#ffa62b", "#e8e8e8"], green: ["#000000", "#33ff66", "#c8ffd6"],
  contrast: ["#000000", "#ffd500", "#ffffff"], light: ["#ffffff", "#8a4b00", "#141414"],
};

export default function SET(_: FnProps) {
  const prefs = usePrefs((s) => s.prefs);
  const meta = useApi<{ app_name: string; brand: Record<string, string> }>("/api/meta");
  const [layouts, setLayouts] = useState<string[]>([]);
  const [state, setState] = useState<"saved" | "saving" | string>("saved");
  const timer = useRef<number | undefined>(undefined);
  const setDecimals = useStore((s) => s.setDecimals);
  const [tzOther, setTzOther] = useState("");
  useEffect(() => {
    api<{ layouts: { name: string }[] }>("/api/layouts").then((r) => setLayouts(r.layouts.map((l) => l.name))).catch(() => {});
  }, []);

  const update = (ch: Partial<Prefs>) => {
    const next = { ...prefs, ...ch };
    applyPrefs(next);
    if (ch.decimals !== undefined) setDecimals(ch.decimals);
    const bad = next.aliases.map((a) => aliasError(a, next.aliases, CODES)).find(Boolean);
    if (bad) {
      setState(`not saved — fix the alias: ${bad}`);
      return;
    }
    setState("saving");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(async () => {
      try {
        await put("/api/settings", next);
        setState("saved");
      } catch (e: any) {
        setState(`not saved — ${e.message}`);
      }
    }, 400);
  };
  const setAlias = (i: number, ch: Partial<Alias>) => update({ aliases: prefs.aliases.map((a, j) => (j === i ? { ...a, ...ch } : a)) });

  return (
    <div className="pad" style={{ overflow: "auto", height: "100%" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <span className="label" style={{ fontWeight: 700 }}>SETTINGS</span>
        <span className={state === "saved" ? "up" : state === "saving" ? "muted" : "down"}>{state === "saved" ? "✓ saved" : state === "saving" ? "saving…" : state}</span>
      </div>
      <div className="grid-2" style={{ gap: 14 }}>
        <div>
          <div className="section-h">APPEARANCE</div>
          <div className="kv">
            <span className="k">Theme</span>
            <span className="v" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {THEMES.map(([t, label]) => (
                <button key={t} className={`btn sm ${prefs.theme === t ? "on" : ""}`} onClick={() => update({ theme: t })}>
                  <span style={{ display: "inline-flex", border: "1px solid var(--line-2)", marginRight: 4, verticalAlign: "middle" }}>
                    {SWATCH[t].map((c) => <span key={c} style={{ width: 8, height: 10, background: c, display: "inline-block" }} />)}
                  </span>
                  {label}
                </button>
              ))}
            </span>
            <span className="k">Font size</span>
            <span className="v">
              <input type="range" min={10} max={18} value={prefs.fontSize} onChange={(e) => update({ fontSize: Number(e.target.value) })} /> {prefs.fontSize}px
            </span>
            <span className="k">Density</span>
            <span className="v" style={{ display: "flex", gap: 4 }}>
              {(["compact", "normal", "comfortable"] as Density[]).map((d) => (
                <button key={d} className={`btn sm ${prefs.density === d ? "on" : ""}`} onClick={() => update({ density: d })}>{d}</button>
              ))}
            </span>
          </div>

          <div className="section-h">STARTUP</div>
          <div className="kv">
            <span className="k">Layout on startup</span>
            <span className="v">
              <select className="inp" value={prefs.defaultLayout ?? ""} onChange={(e) => update({ defaultLayout: e.target.value || null })}>
                <option value="">Last workspace (as you left it)</option>
                {layouts.map((l) => <option key={l} value={l}>{l}</option>)}
              </select>
              {!layouts.length && <span className="muted"> save one with LAYOUTS ▾ first</span>}
            </span>
            <span className="k">Default decimals</span>
            <span className="v">
              <input className="inp" type="number" min={0} max={6} style={{ width: 50 }} value={prefs.decimals} onChange={(e) => update({ decimals: Math.max(0, Math.min(6, Number(e.target.value) || 0)) })} />
              <span className="muted"> (tables also have − / + buttons)</span>
            </span>
          </div>

          <div className="section-h">TIME & NUMBERS</div>
          <div className="kv">
            <span className="k">Show times in</span>
            <span className="v">
              <select className="inp" value={TIME_ZONES.some(([z]) => z === prefs.timeZone) ? prefs.timeZone : "__other"} onChange={(e) => e.target.value !== "__other" && update({ timeZone: e.target.value })}>
                {TIME_ZONES.map(([z, l]) => <option key={z} value={z}>{l}</option>)}
                <option value="__other">Other…</option>
              </select>{" "}
              <input className="inp" style={{ width: 150 }} placeholder="e.g. Europe/Paris" value={tzOther} onChange={(e) => setTzOther(e.target.value)} />
              <button className="btn sm" onClick={() => tzOther && update({ timeZone: tzOther.trim() })}>USE</button>
              <div className="muted">now: {fmtTime(new Date().toISOString(), true)} · market data timestamps are converted; exchange session times stay local to each exchange</div>
            </span>
            <span className="k">Number format</span>
            <span className="v">
              <select className="inp" value={prefs.numberFormat} onChange={(e) => update({ numberFormat: e.target.value as NumberFormat })}>
                {NUMBER_FORMATS.map(([f, ex]) => <option key={f} value={f}>{ex}</option>)}
              </select>
              <span className="muted"> preview {fmt(1234567.891, prefs.decimals)}</span>
            </span>
          </div>
        </div>

        <div>
          <div className="section-h">COMMAND ALIASES</div>
          <div className="muted">Type the alias name in any panel's command line. A layout alias loads a saved layout; a command alias runs one or more commands, separated by “;” — the first in the current panel, the next in the panel after it, and so on.</div>
          <table className="legs-table" style={{ marginTop: 4 }}>
            <thead><tr><th>Name</th><th>Kind</th><th>Layout / commands</th><th /></tr></thead>
            <tbody>
              {prefs.aliases.map((a, i) => {
                const err = aliasError(a, prefs.aliases, CODES);
                return (
                  <tr key={i}>
                    <td><input className="inp" style={{ width: 90 }} value={a.name} onChange={(e) => setAlias(i, { name: e.target.value.toUpperCase().replace(/\s/g, "") })} /></td>
                    <td>
                      <select className="inp" value={a.kind} onChange={(e) => setAlias(i, { kind: e.target.value as Alias["kind"], value: "" })}>
                        <option value="layout">layout</option><option value="command">command(s)</option>
                      </select>
                    </td>
                    <td>
                      {a.kind === "layout" ? (
                        <select className="inp" value={a.value} onChange={(e) => setAlias(i, { value: e.target.value })}>
                          <option value="">choose…</option>{layouts.map((l) => <option key={l} value={l}>{l}</option>)}
                        </select>
                      ) : (
                        <input className="inp" style={{ width: 260 }} placeholder="AAPL CH 1Y; MSFT DES; NEWS" value={a.value} onChange={(e) => setAlias(i, { value: e.target.value })} />
                      )}
                      {err && <div className="down" style={{ fontSize: 11 }}>{err}</div>}
                    </td>
                    <td><button className="btn sm" onClick={() => update({ aliases: prefs.aliases.filter((_, j) => j !== i) })}>×</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <button className="btn sm" style={{ marginTop: 4 }} onClick={() => update({ aliases: [...prefs.aliases, { name: `ALIAS${prefs.aliases.length + 1}`, kind: "layout", value: layouts[0] ?? "" }] })}>+ ADD ALIAS</button>

          <div className="section-h">APP NAME & LOGO</div>
          <div className="kv">
            <span className="k">Name</span><span className="v label">{meta.data?.app_name}</span>
            <span className="k">Logo</span><span className="v">{meta.data?.brand?.logo ? <span className="label">{meta.data.brand.logo}</span> : <span className="muted">built-in mark</span>}</span>
          </div>
          <div className="muted">Set in <b>atlas.config.json</b> next to start.bat: "app_name", "short_name" and optional "logo" (path to a .png / .svg / .ico inside the app folder). Restart to apply.</div>

          <div className="section-h">DESKTOP APP & START AT LOGIN (WINDOWS)</div>
          <div className="muted" style={{ lineHeight: 1.6 }}>
            <div><span className="kbd">python run.py --install-shortcut</span> — Desktop + Start-menu icon that opens {meta.data?.app_name ?? "the app"} in its own Microsoft Edge window (no tabs or address bar) and starts the server if needed.</div>
            <div><span className="kbd">python run.py --install-autostart</span> — start the server in the background at login (alerts, morning brief).</div>
            <div><span className="kbd">python run.py --stop</span> — stop the background server · <span className="kbd">--remove-shortcut</span> / <span className="kbd">--remove-autostart</span> to undo.</div>
          </div>

          <div className="section-h">KEYBOARD</div>
          <div className="kv">
            <span className="k">Ctrl+Shift+← ↑ → ↓</span><span className="v">move to the panel in that direction</span>
            <span className="k">Ctrl/Alt+1…6</span><span className="v">focus panel 1…6</span>
            <span className="k">Ctrl+K</span><span className="v">command palette</span>
            <span className="k">/ · Esc</span><span className="v">focus the command line · go back</span>
            <span className="k">F1</span><span className="v">help</span>
            <span className="k">RECENT ▾ (top bar)</span><span className="v">recently used tickers</span>
          </div>
          <button className="btn sm" style={{ marginTop: 8 }} onClick={() => update({ ...DEFAULT_PREFS, aliases: prefs.aliases })}>RESET APPEARANCE & FORMATS</button>
        </div>
      </div>
    </div>
  );
}
