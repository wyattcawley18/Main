import { useApi } from "../core/hooks";
import { cls, fmt, fmtInt, fmtPct, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { useStore } from "../core/store";
import { ErrorBox, Loading } from "../components/Status";
import { Spark } from "../components/Spark";
import type { FnProps } from ".";

interface Obs { date: string; value: number }
interface Tile {
  id: string;
  title: string;
  display: "level" | "yoy" | "change";
  error?: { reason: string };
  last?: Obs;
  prev?: Obs | null;
  year_ago?: Obs | null;
  chg?: number | null;
  yoy_mode?: "pct" | "diff";
  yoy_pct?: number | null;
  yoy_diff?: number | null;
  units?: string;
  frequency?: string;
  spark?: { points: [string, number][]; of: number };
  next_release?: { date: string | null; release?: string; why?: string | null };
  meta?: Meta;
}
interface Resp {
  groups: { group: string; tiles: Tile[] }[];
  fred_key: boolean;
  notes: string[];
}

const dec = (v: number) => (Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 100 ? 1 : 2);
const num = (v: number | null | undefined) => (v == null ? "N/A" : Math.abs(v) >= 1000 ? fmtInt(v) : fmt(v, dec(v)));
const signed = (v: number | null | undefined) => (v == null ? "N/A" : `${v > 0 ? "+" : ""}${num(v)}`);

function TileView({ t, onOpen }: { t: Tile; onOpen: () => void }) {
  if (t.error || !t.last) {
    return (
      <div className="macro-tile" onClick={onOpen} data-tip={t.error?.reason}>
        <div className="label">{t.title}</div>
        <div className="na">N/A — {t.error?.reason ?? "no data"}</div>
      </div>
    );
  }
  const yoy = t.yoy_mode === "diff" ? t.yoy_diff : t.yoy_pct;
  const yoyTxt = t.yoy_mode === "diff" ? signed(t.yoy_diff) : fmtPct(t.yoy_pct);
  const head = t.display === "yoy" ? fmtPct(t.yoy_pct) : t.display === "change" ? signed(t.chg) : num(t.last.value);
  const headCls = t.display === "level" ? "label" : cls(t.display === "yoy" ? t.yoy_pct : t.chg);
  const tip =
    `${t.title} (${t.id})${t.units ? ` · ${t.units}` : ""}${t.frequency ? ` · ${t.frequency}` : ""}\n` +
    `Latest ${t.last.date}: ${num(t.last.value)}\n` +
    (t.prev ? `Prior ${t.prev.date}: ${num(t.prev.value)} → change ${signed(t.chg)} (computed)\n` : "") +
    (t.year_ago ? `Year ago ${t.year_ago.date}: ${num(t.year_ago.value)} → YoY ${yoyTxt}${t.yoy_mode === "diff" ? " (difference)" : ""} (computed)\n` : "YoY: no observation a year earlier\n") +
    `${metaTip(t.meta)}\nClick to open in ECO`;
  const nr = t.next_release;
  return (
    <div className="macro-tile" onClick={onOpen} data-tip={tip}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
        <span className="label" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{t.title}</span>
        <span className="muted">{t.last.date}</span>
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", gap: 6 }}>
        <div>
          <div className={headCls} style={{ fontSize: 18, fontWeight: 700 }}>{head}{t.display === "yoy" ? <span className="muted" style={{ fontSize: 10 }}> YoY</span> : ""}</div>
          <div style={{ fontSize: 11 }}>
            {t.display !== "level" && <span className="muted">lvl {num(t.last.value)} · </span>}
            <span className="muted">chg </span><span className={cls(t.chg)}>{signed(t.chg)}</span>
            {t.display !== "yoy" && (<><span className="muted"> · YoY </span><span className={cls(yoy)}>{yoyTxt}</span></>)}
          </div>
        </div>
        {t.spark && <Spark points={t.spark.points} w={96} h={30} tip={`${t.spark.points.length} of ${t.spark.of} observations over 2 years (real points, thinned for drawing)`} />}
      </div>
      <div style={{ fontSize: 10 }} className="muted">
        next release:{" "}
        {nr?.date ? <span className="label" data-tip={`${nr.release} · FRED release calendar`}>{nr.date}</span> : <span className="na" data-tip={nr?.why ?? ""}>N/A</span>}
      </div>
    </div>
  );
}

export default function MACRO({ panel }: FnProps) {
  const { data, error, loading } = useApi<Resp>("/api/macro", 300000);
  const run = useStore((s) => s.run);
  if (loading && !data) return <Loading what="US macro dashboard (first load fetches ~28 FRED series)" />;
  if (error && !data) return <ErrorBox error={error} what="macro dashboard" />;
  if (!data) return null;
  return (
    <div className="pad">
      {!data.fred_key && (
        <div className="warn" style={{ marginBottom: 4 }}>
          Next-release dates need a free FRED_API_KEY (values and charts work without it, via FRED's public CSV).
        </div>
      )}
      {data.groups.map((g) => (
        <div key={g.group} style={{ marginBottom: 6 }}>
          <div className="section-h">{g.group.toUpperCase()}</div>
          <div className="macro-grid">
            {g.tiles.map((t) => <TileView key={t.id} t={t} onOpen={() => run(panel, `ECO ${t.id}`)} />)}
          </div>
        </div>
      ))}
      <div className="muted" style={{ fontSize: 10 }}>{data.notes.join(" ")}</div>
    </div>
  );
}
