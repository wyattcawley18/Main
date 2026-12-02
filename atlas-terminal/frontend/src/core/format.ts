import type { Field, Meta } from "./types";
import { getPrefs, numberLocale, tzOption } from "./prefs";

const nfCache = new Map<string, Intl.NumberFormat>();
function nf(min: number, max: number): Intl.NumberFormat {
  const { locale, grouping } = numberLocale(getPrefs().numberFormat);
  const k = `${locale}:${grouping}:${min}:${max}`;
  let f = nfCache.get(k);
  if (!f) {
    f = new Intl.NumberFormat(locale, { minimumFractionDigits: min, maximumFractionDigits: max, useGrouping: grouping });
    nfCache.set(k, f);
  }
  return f;
}

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/** Thousands separators, fixed decimals. */
export function fmt(v: unknown, decimals = 2): string {
  if (!isNum(v)) return "N/A";
  return nf(decimals, decimals).format(v);
}

export function fmtInt(v: unknown): string {
  return isNum(v) ? nf(0, 0).format(Math.round(v)) : "N/A";
}

export function fmtPct(v: unknown, decimals = 2, sign = true): string {
  if (!isNum(v)) return "N/A";
  return `${sign && v > 0 ? "+" : ""}${nf(decimals, decimals).format(v)}%`;
}

export function fmtChg(v: unknown, decimals = 2): string {
  if (!isNum(v)) return "N/A";
  return `${v > 0 ? "+" : ""}${nf(decimals, decimals).format(v)}`;
}

/** 1.23T / 456.70B / 12.30M / 9,876 */
export function fmtBig(v: unknown, decimals = 2): string {
  if (!isNum(v)) return "N/A";
  const a = Math.abs(v);
  if (a >= 1e12) return `${nf(decimals, decimals).format(v / 1e12)}T`;
  if (a >= 1e9) return `${nf(decimals, decimals).format(v / 1e9)}B`;
  if (a >= 1e6) return `${nf(decimals, decimals).format(v / 1e6)}M`;
  if (a >= 1e4) return `${nf(1, 1).format(v / 1e3)}K`;
  return nf(0, decimals).format(v);
}

export function cls(v: unknown): string {
  if (!isNum(v) || v === 0) return "flat";
  return v > 0 ? "up" : "down";
}

export function fmtTime(iso?: string | null, withDate = false): string {
  if (!iso) return "N/A";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const timeZone = tzOption(getPrefs().timeZone);
  const day = (x: Date) => x.toLocaleDateString("en-CA", { timeZone });
  const sameDay = day(d) === day(new Date());
  const time = d.toLocaleTimeString("en-GB", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone });
  if (sameDay && !withDate) return time;
  return `${day(d)} ${time.slice(0, 5)}`;
}

export function fmtDate(iso?: string | number | null): string {
  if (iso === null || iso === undefined || iso === "") return "N/A";
  if (typeof iso === "string" && /^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;   // a calendar date has no time zone
  const d = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  return d.toLocaleDateString("en-CA", { timeZone: tzOption(getPrefs().timeZone) });
}

export function freshLabel(fr?: string, dm?: number | null): string {
  if (!fr) return "";
  if (fr === "DELAYED") return dm ? `DELAYED ${dm}m` : "DELAYED";
  return fr;
}

/** Hover text: source + timestamps for any value. */
export function metaTip(m?: Partial<Meta> | null, extra?: string): string {
  if (!m) return extra || "";
  const lines = [
    `Source:    ${m.source ?? "?"}`,
    `Freshness: ${freshLabel(m.freshness, m.delay_min)}${m.stale ? "  (STALE — live refresh failed)" : ""}`,
  ];
  if (m.as_of) lines.push(`Data time: ${fmtTime(m.as_of, true)} (${new Date(m.as_of).toUTCString().slice(17, 22)} UTC)`);
  if (m.fetched_at) lines.push(`Fetched:   ${fmtTime(m.fetched_at, true)}${m.cached ? "  (cache)" : ""}`);
  if (m.note) lines.push(`Note:      ${m.note}`);
  if (extra) lines.push(extra);
  return lines.join("\n");
}

export function fieldTip(f?: Field | null, extra?: string): string {
  if (!f) return extra || "";
  if (f.v === null || f.v === undefined) return `N/A — ${f.na || "not available"}${f.src ? `\nSource checked: ${f.src}` : ""}`;
  return metaTip({ source: f.src, freshness: f.fr, delay_min: f.dm, as_of: f.t, note: f.note ?? undefined }, extra);
}
