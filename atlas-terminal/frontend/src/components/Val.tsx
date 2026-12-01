import type { ReactNode } from "react";
import { useStore } from "../core/store";
import { cls, fieldTip, fmt, fmtBig, fmtChg, fmtDate, fmtInt, fmtPct, freshLabel, isNum, metaTip } from "../core/format";
import type { Field, Meta } from "../core/types";

export type Kind = "num" | "price" | "pct" | "pctu" | "chg" | "big" | "int" | "text" | "date" | "ratio" | "pctRaw";

export function formatKind(v: unknown, kind: Kind, decimals: number): string {
  switch (kind) {
    case "price":
    case "num":
    case "ratio":
      return fmt(v, decimals);
    case "pct":
      return fmtPct(v, decimals);
    case "pctu":
      return fmtPct(v, decimals, false);
    case "pctRaw":
      return isNum(v) ? fmtPct(v * 100, decimals) : "N/A";
    case "chg":
      return fmtChg(v, decimals);
    case "big":
      return fmtBig(v, decimals);
    case "int":
      return fmtInt(v);
    case "date":
      return fmtDate(v as string);
    default:
      return v === null || v === undefined || v === "" ? "N/A" : String(v);
  }
}

/** Render a backend Field (value + source). N/A shows the reason on hover. */
export function Val({ f, kind = "num", color, decimals, className }: { f?: Field | null; kind?: Kind; color?: boolean; decimals?: number; className?: string }) {
  const d = useStore((s) => s.decimals);
  const dec = decimals ?? d;
  if (!f || f.v === null || f.v === undefined) {
    return (
      <span className={`na ${className || ""}`} data-tip={fieldTip(f || { v: null, na: "not available" })}>
        N/A
      </span>
    );
  }
  const c = color ? cls(f.v) : "";
  return (
    <span className={`${c} ${className || ""}`} data-tip={fieldTip(f)}>
      {formatKind(f.v, kind, dec)}
    </span>
  );
}

/** Raw value with a Meta for its tooltip. */
export function MV({ v, meta, kind = "num", color, decimals, na, children }: { v: unknown; meta?: Meta | null; kind?: Kind; color?: boolean; decimals?: number; na?: string; children?: ReactNode }) {
  const d = useStore((s) => s.decimals);
  if (v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v))) {
    return (
      <span className="na" data-tip={`N/A — ${na || "not provided by source"}${meta ? `\nSource checked: ${meta.source}` : ""}`}>
        N/A
      </span>
    );
  }
  return (
    <span className={color ? cls(v) : ""} data-tip={metaTip(meta)}>
      {children ?? formatKind(v, kind, decimals ?? d)}
    </span>
  );
}

export function Fresh({ meta, fr, dm, stale }: { meta?: Meta | null; fr?: string; dm?: number; stale?: boolean }) {
  const f = meta?.freshness || fr;
  if (!f) return null;
  const isStale = meta?.stale || stale;
  const c = isStale ? "stale" : f === "REAL-TIME" ? "rt" : f === "DELAYED" ? "dl" : "eod";
  return (
    <span className={`tag ${c}`} data-tip={meta ? metaTip(meta) : undefined}>
      {isStale ? "STALE " : ""}
      {freshLabel(f, meta?.delay_min ?? dm)}
    </span>
  );
}

export function SourceLine({ meta, extra }: { meta?: Meta | null; extra?: string }) {
  if (!meta) return null;
  return (
    <span className="muted" data-tip={metaTip(meta)}>
      {meta.source} · <Fresh meta={meta} /> {extra}
    </span>
  );
}
