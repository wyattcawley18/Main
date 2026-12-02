import { create } from "zustand";
import { FN_BY_CODE } from "./functions";
import { parseCommand } from "./commands";
import { getPrefs, pushRecent, resolveAlias } from "./prefs";
import { api } from "./api";

export type LinkColor = "R" | "G" | "B" | "Y" | null;
export const LINK_COLORS: LinkColor[] = [null, "R", "G", "B", "Y"];
export type LayoutCount = 1 | 2 | 4 | 6;

export interface View {
  ticker: string | null;
  fn: string;
  args: string[];
}

export interface PanelState extends View {
  id: number;
  link: LinkColor;
  back: View[];
  history: string[];
}

export interface WorkspaceSnapshot {
  count: LayoutCount;
  panels: { ticker: string | null; fn: string; args: string[]; link: LinkColor }[];
  sizes?: Record<string, number[]>;
}

interface State {
  count: LayoutCount;
  panels: PanelState[];
  focused: number;
  decimals: number;
  sizes: Record<string, number[]>;
  palette: boolean;
  help: boolean;
  recent: string[];
  setCount: (c: LayoutCount) => void;
  focus: (i: number) => void;
  run: (panel: number, command: string) => string | null;
  navigate: (panel: number, view: Partial<View>, opts?: { propagate?: boolean }) => void;
  setTicker: (panel: number, ticker: string) => void;
  back: (panel: number) => void;
  cycleLink: (panel: number) => void;
  setLink: (panel: number, link: LinkColor) => void;
  setDecimals: (d: number) => void;
  setSizes: (key: string, sizes: number[]) => void;
  setPalette: (v: boolean) => void;
  setHelp: (v: boolean) => void;
  snapshot: () => WorkspaceSnapshot;
  restore: (s: WorkspaceSnapshot) => void;
}

const DEFAULT_PANELS: View[] = [
  { ticker: "AAPL", fn: "CH", args: [] },
  { ticker: "AAPL", fn: "DES", args: [] },
  { ticker: null, fn: "WL", args: [] },
  { ticker: "AAPL", fn: "Q", args: [] },
  { ticker: null, fn: "NEWS", args: [] },
  { ticker: null, fn: "WM", args: [] },
];
const DEFAULT_LINKS: LinkColor[] = ["R", "R", null, "R", null, null];

function makePanels(): PanelState[] {
  return DEFAULT_PANELS.map((v, i) => ({ ...v, id: i, link: DEFAULT_LINKS[i], back: [], history: [] }));
}

/** Functions that work without a ticker but use one when present. */
export const TICKER_AWARE = new Set(["NEWS", "ALRT", "INST", "INSD", "ETF", "BACKTEST"]);

const STORAGE_KEY = "atlas.workspace.v1";

function load(): Partial<State> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const s = JSON.parse(raw);
    const base = makePanels();
    const panels = base.map((p, i) => ({ ...p, ...(s.panels?.[i] || {}), id: i, back: [] as View[] }));
    return { count: s.count || 4, panels, decimals: s.decimals ?? 2, sizes: s.sizes || {}, recent: Array.isArray(s.recent) ? s.recent.slice(0, 15) : [] };
  } catch {
    return {};
  }
}

function persist(st: State) {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        count: st.count,
        decimals: st.decimals,
        sizes: st.sizes,
        panels: st.panels.map((p) => ({ ticker: p.ticker, fn: p.fn, args: p.args, link: p.link, history: p.history.slice(-50) })),
        recent: st.recent,
      }),
    );
  } catch {
    /* storage unavailable: workspace still works for this session */
  }
}

export const useStore = create<State>((set, get) => ({
  count: 4,
  panels: makePanels(),
  focused: 0,
  decimals: 2,
  sizes: {},
  palette: false,
  help: false,
  recent: [],
  ...load(),

  setCount: (c) => set((s) => ({ count: c, focused: Math.min(s.focused, c - 1) })),
  focus: (i) => set((s) => ({ focused: Math.max(0, Math.min(i, s.count - 1)) })),

  run: (panel, command) => {
    const alias = resolveAlias(command, getPrefs().aliases);
    if (alias) {
      if (alias.kind === "layout") {
        api<{ layouts: { name: string; layout: WorkspaceSnapshot }[] }>("/api/layouts")
          .then((r) => {
            const l = r.layouts.find((x) => x.name.toLowerCase() === alias.name.toLowerCase());
            if (l) get().restore(l.layout);
            else window.dispatchEvent(new CustomEvent("atlas-toast", { detail: `Alias layout “${alias.name}” is not saved any more` }));
          })
          .catch(() => {});
        return null;
      }
      // command alias: one command per panel, starting with this one
      const n = get().count;
      for (let i = 0; i < alias.commands.length; i++) {
        const err = get().run((panel + i) % n, alias.commands[i]);
        if (err) return `${command.trim().toUpperCase()}: ${err}`;
      }
      return null;
    }
    const cmd = parseCommand(command);
    if (!cmd) return `Unrecognized command: ${command.trim().toUpperCase()}`;
    const p = get().panels[panel];
    // A bare ticker keeps the panel's function if it is ticker-based (e.g. CH, NEWS), else opens DES.
    const keep = FN_BY_CODE.get(p.fn)?.needsTicker || TICKER_AWARE.has(p.fn);
    const fn = cmd.fn || (keep ? p.fn : "DES");
    const def = FN_BY_CODE.get(fn);
    if (!def) return `Unknown function: ${fn}`;
    const ticker = cmd.ticker || p.ticker;
    if (def.needsTicker && !ticker) return `${fn} needs a ticker — e.g. ${def.example}`;
    set((s) => ({
      panels: s.panels.map((x, i) => (i === panel ? { ...x, history: [...x.history.filter((h) => h !== command.trim().toUpperCase()), command.trim().toUpperCase()].slice(-100) } : x)),
    }));
    get().navigate(panel, { ticker: ticker ?? null, fn, args: cmd.args }, { propagate: !!cmd.ticker });
    return null;
  },

  navigate: (panel, view, opts) => {
    set((s) => {
      const src = s.panels[panel];
      const next: View = {
        ticker: view.ticker !== undefined ? view.ticker : src.ticker,
        fn: view.fn ?? src.fn,
        args: view.args ?? (view.fn && view.fn !== src.fn ? [] : src.args),
      };
      const changedTicker = next.ticker !== src.ticker;
      const recent = next.ticker && (changedTicker || !s.recent.length) ? pushRecent(s.recent, next.ticker) : s.recent;
      const panels = s.panels.map((p, i) => {
        if (i === panel) {
          const same = p.ticker === next.ticker && p.fn === next.fn && p.args.join(" ") === next.args.join(" ");
          return same ? p : { ...p, ...next, back: [...p.back, { ticker: p.ticker, fn: p.fn, args: p.args }].slice(-50) };
        }
        if (opts?.propagate !== false && changedTicker && src.link && p.link === src.link && next.ticker) {
          if (p.ticker === next.ticker) return p;
          return { ...p, ticker: next.ticker, back: [...p.back, { ticker: p.ticker, fn: p.fn, args: p.args }].slice(-50) };
        }
        return p;
      });
      return { panels, recent };
    });
  },

  setTicker: (panel, ticker) => get().navigate(panel, { ticker }, { propagate: true }),

  back: (panel) =>
    set((s) => ({
      panels: s.panels.map((p, i) => {
        if (i !== panel || !p.back.length) return p;
        const prev = p.back[p.back.length - 1];
        return { ...p, ...prev, back: p.back.slice(0, -1) };
      }),
    })),

  cycleLink: (panel) => {
    const cur = get().panels[panel].link;
    const next = LINK_COLORS[(LINK_COLORS.indexOf(cur) + 1) % LINK_COLORS.length];
    get().setLink(panel, next);
  },
  setLink: (panel, link) =>
    set((s) => {
      // joining a group adopts the group's current ticker
      const peer = link ? s.panels.find((p, i) => i !== panel && p.link === link && p.ticker) : undefined;
      return {
        panels: s.panels.map((p, i) => (i === panel ? { ...p, link, ticker: peer?.ticker ?? p.ticker } : p)),
      };
    }),

  setDecimals: (d) => set({ decimals: Math.max(0, Math.min(6, d)) }),
  setSizes: (key, sizes) => set((s) => ({ sizes: { ...s.sizes, [key]: sizes } })),
  setPalette: (v) => set({ palette: v }),
  setHelp: (v) => set({ help: v }),

  snapshot: () => {
    const s = get();
    return { count: s.count, sizes: s.sizes, panels: s.panels.map((p) => ({ ticker: p.ticker, fn: p.fn, args: p.args, link: p.link })) };
  },
  restore: (snap) =>
    set((s) => ({
      count: snap.count,
      sizes: snap.sizes || {},
      focused: 0,
      panels: s.panels.map((p, i) => (snap.panels[i] ? { ...p, ...snap.panels[i], back: [] } : p)),
    })),
}));

useStore.subscribe((st) => persist(st));
