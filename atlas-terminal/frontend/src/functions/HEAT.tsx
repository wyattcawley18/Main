import { useEffect, useMemo, useRef, useState } from "react";
import { useApi } from "../core/hooks";
import { fmt, fmtBig, fmtPct, metaTip } from "../core/format";
import { squarify } from "../core/treemap";
import { useStore } from "../core/store";
import type { Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Row {
  symbol: string;
  name: string;
  sector: string;
  weight: number;
  market_cap: number | null;
  change_pct: number | null;
  last: number | null;
  as_of: string | null;
}
interface Resp {
  members_meta: Meta;
  quotes_meta: Meta;
  rows: Row[];
}

function color(p: number | null, cap: number): string {
  if (p == null) return "#2a2f36";
  const t = Math.max(-1, Math.min(1, p / cap));
  if (Math.abs(t) < 0.03) return "#3a3f45";
  const a = 0.25 + 0.75 * Math.abs(t);
  return t > 0 ? `rgba(16, 160, 80, ${a})` : `rgba(210, 40, 40, ${a})`;
}

export default function HEAT({ panel }: FnProps) {
  const { data, error, loading } = useApi<Resp>("/api/heat", 60000);
  const host = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 800, h: 500 });
  const [cap, setCap] = useState(3);
  const [sector, setSector] = useState<string | null>(null);
  const setTicker = useStore((s) => s.setTicker);
  const run = useStore((s) => s.run);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, [data]);

  const { tiles, sectors, missing } = useMemo(() => {
    if (!data) return { tiles: [], sectors: [], missing: 0 };
    const usable = data.rows.filter((r) => r.market_cap && r.market_cap > 0 && (!sector || r.sector === sector));
    const missing = data.rows.filter((r) => !r.market_cap).length;
    const bySector = new Map<string, Row[]>();
    for (const r of usable) bySector.set(r.sector, [...(bySector.get(r.sector) || []), r]);
    const secItems = [...bySector.entries()].map(([s, rs]) => ({ value: rs.reduce((a, r) => a + (r.market_cap || 0), 0), data: { s, rs } }));
    const secRects = squarify(secItems, { x: 0, y: 0, w: size.w, h: size.h });
    const tiles: { r: Row; x: number; y: number; w: number; h: number }[] = [];
    const sectors: { s: string; x: number; y: number; w: number; h: number; chg: number | null }[] = [];
    for (const sr of secRects) {
      const head = sr.h > 40 && sr.w > 60 ? 14 : 0;
      const capSum = sr.data.rs.reduce((a, r) => a + (r.market_cap || 0), 0);
      const wchg = sr.data.rs.reduce((a, r) => a + (r.change_pct ?? 0) * (r.market_cap || 0), 0);
      const covered = sr.data.rs.filter((r) => r.change_pct != null).reduce((a, r) => a + (r.market_cap || 0), 0);
      sectors.push({ s: sr.data.s, x: sr.x, y: sr.y, w: sr.w, h: sr.h, chg: covered ? wchg / covered : null });
      for (const t of squarify(sr.data.rs.map((r) => ({ value: r.market_cap!, data: r })), { x: sr.x + 1, y: sr.y + head + 1, w: sr.w - 2, h: sr.h - head - 2 }))
        tiles.push({ r: t.data, x: t.x, y: t.y, w: t.w, h: t.h });
      void capSum;
    }
    return { tiles, sectors, missing };
  }, [data, size, sector]);

  if (loading && !data) return <Loading what="S&P 500 heatmap" />;
  if (error && !data) return <ErrorBox error={error} what="S&P 500 heatmap" />;
  if (!data) return null;
  const allSectors = Array.from(new Set(data.rows.map((r) => r.sector))).sort();
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <button className={`btn sm ${!sector ? "on" : ""}`} onClick={() => setSector(null)}>ALL SECTORS</button>
        <select className="inp" value={sector || ""} onChange={(e) => setSector(e.target.value || null)}>
          <option value="">zoom to sector…</option>
          {allSectors.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <span className="muted">color scale ±</span>
        {[1, 2, 3, 5].map((c) => (
          <button key={c} className={`btn sm ${cap === c ? "on" : ""}`} onClick={() => setCap(c)}>{c}%</button>
        ))}
        <span style={{ marginLeft: "auto" }} />
        <span className="muted" data-tip={`${metaTip(data.members_meta)}\n---\n${metaTip(data.quotes_meta)}`}>
          {data.rows.length} members (SPY holdings {data.members_meta.as_of}) · prices {data.quotes_meta.source}
          {missing ? ` · ${missing} without market cap not shown` : ""}
        </span>
      </div>
      <div ref={host} style={{ flex: 1, position: "relative", minHeight: 0, overflow: "hidden" }}>
        {sectors.map((s) => (
          <div key={s.s} style={{ position: "absolute", left: s.x, top: s.y, width: s.w, height: s.h, border: "1px solid #000", background: "#0b0d10" }}>
            {s.h > 40 && s.w > 60 && (
              <div style={{ fontSize: 10, color: "var(--label)", padding: "0 3px", whiteSpace: "nowrap", overflow: "hidden", cursor: "pointer" }} onClick={() => setSector(sector ? null : s.s)} data-tip={`${s.s}: cap-weighted ${s.chg == null ? "N/A" : fmtPct(s.chg)}\nClick to ${sector ? "zoom out" : "zoom in"}`}>
                {s.s.toUpperCase()} <span className={s.chg == null ? "na" : s.chg >= 0 ? "up" : "down"}>{s.chg == null ? "N/A" : fmtPct(s.chg)}</span>
              </div>
            )}
          </div>
        ))}
        {tiles.map(({ r, x, y, w, h }) => (
          <div
            key={r.symbol}
            className="heat-cell"
            style={{ left: x, top: y, width: w, height: h, background: color(r.change_pct, cap) }}
            data-tip={`${r.symbol} — ${r.name}\n${r.sector}\nLast ${fmt(r.last)}  ${r.change_pct == null ? "N/A" : fmtPct(r.change_pct)}\nMkt cap ${fmtBig(r.market_cap)} · index weight ${fmt(r.weight, 3)}%\nQuote time ${r.as_of ?? "N/A"} · ${data.quotes_meta.source}`}
            onClick={() => setTicker(panel, r.symbol)}
            onDoubleClick={() => run(panel, `${r.symbol} DES`)}
          >
            {w > 34 && h > 16 && <div style={{ fontWeight: 700, fontSize: Math.min(16, Math.max(9, Math.sqrt(w * h) / 6)) }}>{r.symbol}</div>}
            {w > 40 && h > 30 && <div>{r.change_pct == null ? "N/A" : fmtPct(r.change_pct)}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}
