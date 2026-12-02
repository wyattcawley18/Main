import { useEffect, useState } from "react";
import { api } from "./core/api";
import { loadSymbols } from "./core/hooks";
import { live } from "./core/live";
import { useStore, type WorkspaceSnapshot } from "./core/store";
import { applyPrefs, DEFAULT_PREFS, getPrefs, neighbour, usePrefs, type Prefs } from "./core/prefs";
import { AlertToaster } from "./components/AlertToaster";
import { HelpOverlay } from "./components/HelpOverlay";
import { Palette } from "./components/Palette";
import { panelInputs } from "./components/Panel";
import { TooltipLayer } from "./components/Tooltip";
import { TopBar } from "./components/TopBar";
import { Workspace } from "./components/Workspace";

export function App() {
  const [appName, setAppName] = useState("Atlas Terminal");
  const [logo, setLogo] = useState<string | null>(null);
  const prefs = usePrefs((s) => s.prefs);
  // number format / time zone / theme changes re-render every panel (state lives in the store, so nothing is lost)
  const prefsKey = `${prefs.numberFormat}|${prefs.timeZone}|${prefs.theme}`;

  useEffect(() => {
    applyPrefs(getPrefs());                 // local copy first: no flash of the default theme
    api<{ settings: Prefs }>("/api/settings")
      .then(async (r) => {
        const p = { ...DEFAULT_PREFS, ...r.settings };
        applyPrefs(p);
        const st = useStore.getState();
        let first = false;
        try {
          first = !sessionStorage.getItem("atlas.started");
          sessionStorage.setItem("atlas.started", "1");
        } catch {
          first = true;
        }
        if (first) {
          st.setDecimals(p.decimals);
          if (p.defaultLayout) {
            const l = await api<{ layouts: { name: string; layout: WorkspaceSnapshot }[] }>("/api/layouts");
            const hit = l.layouts.find((x) => x.name === p.defaultLayout);
            if (hit) st.restore(hit.layout);
          }
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    api<{ app_name: string; brand?: { logo?: string } }>("/api/meta")
      .then((m) => {
        setAppName(m.app_name);
        if (m.brand?.logo) setLogo("/api/brand/logo");
        document.title = m.app_name;
      })
      .catch(() => {});
    loadSymbols();
    live.connect();
    // Preload function modules when idle so first open of any function is instant.
    const idle = (window as any).requestIdleCallback || ((f: () => void) => setTimeout(f, 800));
    idle(() => {
      import("./functions/DES");
      import("./functions/Q");
      import("./functions/CH");
      import("./functions/WL");
      for (const m of ["FIN", "EST", "CMP", "NEWS", "FIL", "OWN", "DIV", "WM", "MOV", "HEAT", "FX", "CRV", "CMDTY", "CRYPTO", "ECO", "CAL", "SCR", "PORT", "ALRT", "OPT", "CORR", "CALC", "PAPER", "TICKET", "INST", "INSD", "EARN", "ETF", "MACRO", "STRAT", "BACKTEST", "BRIEF", "SET"]) import(`./functions/${m}.tsx`);
    });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const st = useStore.getState();
      const target = e.target as HTMLElement;
      const typing = target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable);
      if ((e.ctrlKey || e.metaKey || e.altKey) && /^[1-6]$/.test(e.key)) {
        const i = Number(e.key) - 1;
        if (i < st.count) {
          e.preventDefault();
          st.focus(i);
          panelInputs[i]?.focus();
        }
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.startsWith("Arrow")) {
        const els = Array.from(document.querySelectorAll<HTMLElement>(".workspace .panel")).slice(0, st.count);
        const rects = els.map((el) => el.getBoundingClientRect());
        const dir = e.key.slice(5).toLowerCase() as "left" | "right" | "up" | "down";
        const to = rects.length > 1 && st.focused < rects.length ? neighbour(rects, st.focused, dir) : null;
        e.preventDefault();
        if (to !== null) {
          st.focus(to);
          panelInputs[to]?.focus();
        }
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        st.setPalette(!st.palette);
        return;
      }
      if (e.key === "F1") {
        e.preventDefault();
        st.setHelp(!st.help);
        return;
      }
      if (e.key === "Escape" && (st.help || st.palette)) {
        st.setHelp(false);
        st.setPalette(false);
        return;
      }
      if (!typing && e.key === "/") {
        e.preventDefault();
        panelInputs[st.focused]?.focus();
        return;
      }
      if (!typing && e.key === "Escape") {
        st.back(st.focused);
        return;
      }
      // Start typing anywhere → goes to the focused panel's command line
      if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && /^[a-zA-Z^]$/.test(e.key) && !st.palette && !st.help) {
        panelInputs[st.focused]?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="app">
      <TopBar appName={appName} logo={logo} />
      <Workspace key={prefsKey} />
      <Palette />
      <HelpOverlay />
      <TooltipLayer />
      <AlertToaster />
    </div>
  );
}
