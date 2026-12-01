import { useMemo, useRef, useState, type ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { downloadCSV } from "../core/csv";
import { cls } from "../core/format";
import { useStore } from "../core/store";
import { formatKind, type Kind } from "./Val";

export interface Col<R> {
  key: string;
  label: string;
  kind?: Kind;
  width?: number;
  /** Value used for sorting, CSV and default rendering. */
  get?: (r: R) => unknown;
  render?: (r: R, decimals: number) => ReactNode;
  tip?: (r: R) => string | undefined;
  color?: boolean | ((r: R) => string);
  headTip?: string;
}

interface Props<R> {
  rows: R[];
  cols: Col<R>[];
  rowKey: (r: R, i: number) => string;
  filename?: string;
  onActivate?: (r: R) => void;
  onSelect?: (r: R | null) => void;
  onKey?: (e: React.KeyboardEvent, r: R | null) => void;
  rowClass?: (r: R) => string | undefined;
  initialSort?: { key: string; dir: 1 | -1 };
  footer?: ReactNode;
  toolbar?: ReactNode;
  emptyText?: string;
}

const NUMERIC: Kind[] = ["num", "price", "pct", "pctu", "chg", "big", "int", "ratio", "pctRaw"];

export function DataTable<R>({ rows, cols, rowKey, filename = "atlas-export", onActivate, onSelect, onKey, rowClass, initialSort, footer, toolbar, emptyText }: Props<R>) {
  const globalDec = useStore((s) => s.decimals);
  const [dec, setDec] = useState<number | null>(null);
  const decimals = dec ?? globalDec;
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(initialSort ?? null);
  const [sel, setSel] = useState<number>(-1);
  const scrollRef = useRef<HTMLDivElement>(null);

  const value = (c: Col<R>, r: R) => (c.get ? c.get(r) : (r as any)[c.key]);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const c = cols.find((x) => x.key === sort.key);
    if (!c) return rows;
    return [...rows].sort((a, b) => {
      const va = value(c, a);
      const vb = value(c, b);
      const na = va === null || va === undefined || (typeof va === "number" && !Number.isFinite(va));
      const nb = vb === null || vb === undefined || (typeof vb === "number" && !Number.isFinite(vb));
      if (na && nb) return 0;
      if (na) return 1; // N/A always last
      if (nb) return -1;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * sort.dir;
      return String(va).localeCompare(String(vb)) * sort.dir;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, sort, cols]);

  const virt = useVirtualizer({ count: sorted.length, getScrollElement: () => scrollRef.current, estimateSize: () => 18, overscan: 20 });

  const widths = cols.map((c) => c.width ?? (NUMERIC.includes(c.kind || "text") ? 90 : 120));
  const total = widths.reduce((a, b) => a + b, 0);

  const exportCsv = () => {
    downloadCSV(
      filename,
      cols.map((c) => c.label),
      sorted.map((r) => cols.map((c) => {
        const v = value(c, r);
        return v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : (v as any);
      })),
    );
  };

  const choose = (i: number) => {
    setSel(i);
    onSelect?.(sorted[i] ?? null);
    virt.scrollToIndex(i, { align: "auto" });
  };

  const keyDown = (e: React.KeyboardEvent) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      choose(Math.min(sorted.length - 1, sel + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      choose(Math.max(0, sel - 1));
    } else if (e.key === "Enter" && sel >= 0 && onActivate) {
      onActivate(sorted[sel]);
    } else if (e.key === "PageDown") {
      e.preventDefault();
      choose(Math.min(sorted.length - 1, sel + 20));
    } else if (e.key === "PageUp") {
      e.preventDefault();
      choose(Math.max(0, sel - 20));
    }
    onKey?.(e, sel >= 0 ? sorted[sel] : null);
  };

  return (
    <div className="dt">
      {toolbar}
      <div className="dt-scroll" ref={scrollRef} tabIndex={0} onKeyDown={keyDown}>
        <div className="dt-head" style={{ width: total }}>
          {cols.map((c, i) => {
            const numeric = NUMERIC.includes(c.kind || "text");
            const arrow = sort?.key === c.key ? (sort.dir === 1 ? " ▲" : " ▼") : "";
            return (
              <div
                key={c.key}
                className={`dt-th ${numeric ? "num" : ""}`}
                style={{ width: widths[i] }}
                data-tip={c.headTip || `Sort by ${c.label}`}
                onClick={() => setSort((s) => (s?.key === c.key ? (s.dir === -1 ? { key: c.key, dir: 1 } : null) : { key: c.key, dir: numeric ? -1 : 1 }))}
              >
                {c.label}
                {arrow}
              </div>
            );
          })}
        </div>
        {sorted.length === 0 ? (
          <div className="empty">{emptyText || "No rows"}</div>
        ) : (
          <div style={{ height: virt.getTotalSize(), position: "relative", width: total }}>
            {virt.getVirtualItems().map((vi) => {
              const r = sorted[vi.index];
              return (
                <div
                  key={rowKey(r, vi.index)}
                  className={`dt-row ${vi.index === sel ? "sel" : ""} ${rowClass?.(r) || ""}`}
                  style={{ transform: `translateY(${vi.start}px)`, width: total }}
                  onClick={() => choose(vi.index)}
                  onDoubleClick={() => onActivate?.(r)}
                >
                  {cols.map((c, i) => {
                    const v = value(c, r);
                    const numeric = NUMERIC.includes(c.kind || "text");
                    const colorCls = typeof c.color === "function" ? c.color(r) : c.color ? cls(v) : "";
                    const content = c.render ? c.render(r, decimals) : formatKind(v, c.kind || "text", decimals);
                    const isNA = !c.render && (v === null || v === undefined || v === "");
                    return (
                      <div key={c.key} className={`dt-td ${numeric ? "num" : ""} ${isNA ? "na" : colorCls}`} style={{ width: widths[i] }} data-tip={c.tip?.(r)}>
                        {content}
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        )}
      </div>
      <div className="dt-foot">
        <span>{sorted.length.toLocaleString()} rows</span>
        <span style={{ marginLeft: "auto" }} />
        {footer}
        <span data-tip="Decimals for this table">dec</span>
        <button className="btn sm" onClick={() => setDec(Math.max(0, decimals - 1))}>
          −
        </button>
        <span className="label">{decimals}</span>
        <button className="btn sm" onClick={() => setDec(Math.min(6, decimals + 1))}>
          +
        </button>
        <button className="btn" onClick={exportCsv} data-tip="Export all rows (current sort) to CSV">
          CSV
        </button>
      </div>
    </div>
  );
}
