/** SET: user preferences (theme, font size, density, default layout, decimals, time zone, number format, aliases).
 * Stored on the server (shared by every window) with a local copy so the UI applies them instantly at startup. */
import { create } from "zustand";

export type Theme = "amber" | "green" | "contrast" | "light";
export type Density = "compact" | "normal" | "comfortable";
export type NumberFormat = "en-US" | "de-DE" | "fr-FR" | "en-IN" | "plain";
export interface Alias { name: string; kind: "layout" | "command"; value: string }
export interface Prefs {
  theme: Theme;
  fontSize: number;
  density: Density;
  defaultLayout: string | null;
  decimals: number;
  timeZone: string; // "local" or an IANA zone
  numberFormat: NumberFormat;
  aliases: Alias[];
}

export const DEFAULT_PREFS: Prefs = { theme: "amber", fontSize: 12, density: "normal", defaultLayout: null, decimals: 2, timeZone: "local", numberFormat: "en-US", aliases: [] };
export const THEMES: [Theme, string][] = [["amber", "Classic amber"], ["green", "Green screen"], ["contrast", "High contrast"], ["light", "Light"]];
export const DENSITY_ROW: Record<Density, number> = { compact: 16, normal: 18, comfortable: 22 };
export const NUMBER_FORMATS: [NumberFormat, string][] = [["en-US", "1,234,567.89"], ["de-DE", "1.234.567,89"], ["fr-FR", "1 234 567,89"], ["en-IN", "12,34,567.89"], ["plain", "1234567.89"]];
export const TIME_ZONES: [string, string][] = [
  ["local", "This computer's time zone"], ["America/New_York", "New York"], ["America/Chicago", "Chicago"], ["America/Los_Angeles", "Los Angeles"],
  ["UTC", "UTC"], ["Europe/London", "London"], ["Europe/Frankfurt", "Frankfurt"], ["Asia/Tokyo", "Tokyo"], ["Asia/Hong_Kong", "Hong Kong"], ["Australia/Sydney", "Sydney"],
];
const KEY = "atlas.prefs.v1";

// ------------------------------------------------------------------ pure helpers (unit-tested)
export function numberLocale(f: NumberFormat): { locale: string; grouping: boolean } {
  return f === "plain" ? { locale: "en-US", grouping: false } : { locale: f, grouping: true };
}

export function tzOption(tz: string): string | undefined {
  return tz === "local" ? undefined : tz;
}

/** Alias names: 2–16 chars, letters/digits/_ , start with a letter, not a function code, unique. Returns an error or null. */
export function aliasError(a: Alias, all: Alias[], functionCodes: Set<string>): string | null {
  const n = a.name.toUpperCase();
  if (!/^[A-Z][A-Z0-9_]{1,15}$/.test(n)) return "2–16 letters, digits or _, starting with a letter";
  if (functionCodes.has(n)) return `${n} is a function code`;
  if (all.filter((x) => x.name.toUpperCase() === n).length > 1) return `${n} is defined twice`;
  if (!a.value.trim()) return a.kind === "layout" ? "choose a saved layout" : "enter one or more commands";
  return null;
}

/** If `input` is exactly an alias name, return what to do: a layout to load, or commands (split on ';'). */
export function resolveAlias(input: string, aliases: Alias[]): { kind: "layout"; name: string } | { kind: "command"; commands: string[] } | null {
  const n = input.trim().toUpperCase();
  const a = aliases.find((x) => x.name.toUpperCase() === n);
  if (!a) return null;
  if (a.kind === "layout") return { kind: "layout", name: a.value };
  return { kind: "command", commands: a.value.split(";").map((c) => c.trim()).filter(Boolean) };
}

export function pushRecent(list: string[], ticker: string, max = 15): string[] {
  const t = ticker.toUpperCase();
  return [t, ...list.filter((x) => x !== t)].slice(0, max);
}

export interface Rect { left: number; top: number; width: number; height: number }

/** Panel to move to with Ctrl+Shift+Arrow: the nearest panel whose centre lies in that direction (ties → least sideways). */
export function neighbour(rects: Rect[], from: number, dir: "left" | "right" | "up" | "down"): number | null {
  const c = (r: Rect) => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 });
  const o = c(rects[from]);
  let best: number | null = null;
  let bestScore = Infinity;
  rects.forEach((r, i) => {
    if (i === from) return;
    const p = c(r);
    const dx = p.x - o.x, dy = p.y - o.y;
    const along = dir === "left" ? -dx : dir === "right" ? dx : dir === "up" ? -dy : dy;
    const side = dir === "left" || dir === "right" ? Math.abs(dy) : Math.abs(dx);
    if (along <= 1) return;
    const score = along + side * 2;
    if (score < bestScore) { bestScore = score; best = i; }
  });
  return best;
}

// ------------------------------------------------------------------ state
function loadLocal(): Prefs {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? { ...DEFAULT_PREFS, ...JSON.parse(raw) } : DEFAULT_PREFS;
  } catch {
    return DEFAULT_PREFS;
  }
}

export const usePrefs = create<{ prefs: Prefs; loaded: boolean; set: (p: Prefs) => void }>((set) => ({
  prefs: loadLocal(),
  loaded: false,
  set: (p) => set({ prefs: p, loaded: true }),
}));

export function getPrefs(): Prefs {
  return usePrefs.getState().prefs;
}

/** Apply to the document: theme attribute, font size and row height variables. */
export function applyPrefs(p: Prefs): void {
  const root = document.documentElement;
  root.dataset.theme = p.theme;
  root.style.setProperty("--fs", `${p.fontSize}px`);
  root.style.setProperty("--row", `${Math.round(DENSITY_ROW[p.density] * (p.fontSize / 12))}px`);
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* storage unavailable: settings still apply for this session */
  }
  usePrefs.getState().set(p);
  window.dispatchEvent(new CustomEvent("atlas-prefs"));
}
