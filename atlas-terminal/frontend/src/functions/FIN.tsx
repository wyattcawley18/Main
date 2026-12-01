import { useState } from "react";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtPct, isNum, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface StRow {
  key: string;
  label: string;
  values: (number | null)[];
  yoy?: (number | null)[];
  sources?: (string | null)[];
  computed?: string;
  unit?: string;
  na?: string;
}
interface StResp {
  source: string;
  meta: Meta;
  columns: { end: string; label: string; filed?: string }[];
  rows: StRow[];
  statement: string;
  period: string;
  fmp_capped?: boolean;
  name?: string;
}

const TABS = [
  ["income", "INCOME"],
  ["balance", "BALANCE"],
  ["cash", "CASH FLOW"],
  ["ratios", "RATIOS"],
] as const;
const PER_SHARE = new Set(["eps_basic", "eps_diluted"]);

function load<T>(k: string, d: T): T {
  try {
    const v = localStorage.getItem(k);
    return v ? JSON.parse(v) : d;
  } catch {
    return d;
  }
}
function save(k: string, v: unknown) {
  try {
    localStorage.setItem(k, JSON.stringify(v));
  } catch {
    /* ignore */
  }
}

export default function FIN({ ticker, args }: FnProps) {
  const [st, setSt] = useState<string>(args.find((a) => ["INCOME", "BALANCE", "CASH", "RATIOS"].includes(a))?.toLowerCase() || load("atlas.fin.st", "income"));
  const [period, setPeriod] = useState<string>(args.includes("Q") || args.includes("QUARTER") ? "quarter" : load("atlas.fin.period", "annual"));
  const [years, setYears] = useState<number>(load("atlas.fin.years", 5));
  const [source, setSource] = useState<string>(load("atlas.fin.source", "auto"));
  const [yoy, setYoy] = useState<boolean>(false);
  const [scale, setScale] = useState<number>(load("atlas.fin.scale", 1e6));
  const set = <T,>(k: string, f: (v: T) => void) => (v: T) => {
    save(k, v);
    f(v);
  };
  const path = ticker ? `/api/fin/${encodeURIComponent(ticker)}?statement=${st}&period=${period}&years=${years}&source=${source}` : null;
  const { data, error, loading } = useApi<StResp>(path);

  if (!ticker) return null;
  const isRatio = st === "ratios";

  const toolbar = (
    <div className="toolbar">
      {TABS.map(([k, l]) => (
        <button key={k} className={`btn sm ${st === k ? "on" : ""}`} onClick={() => set("atlas.fin.st", setSt)(k)}>
          {l}
        </button>
      ))}
      <span className="muted">|</span>
      {(["annual", "quarter"] as const).map((p) => (
        <button key={p} className={`btn sm ${period === p ? "on" : ""}`} onClick={() => set("atlas.fin.period", setPeriod)(p)}>
          {p === "annual" ? "ANNUAL" : "QUARTERLY"}
        </button>
      ))}
      <span className="muted">|</span>
      {[5, 10].map((y) => (
        <button key={y} className={`btn sm ${years === y ? "on" : ""}`} onClick={() => set("atlas.fin.years", setYears)(y)} data-tip={period === "quarter" ? `${y * 4} quarters` : `${y} fiscal years`}>
          {y}Y
        </button>
      ))}
      <span className="muted">|</span>
      {(["auto", "fmp", "sec"] as const).map((s) => (
        <button
          key={s}
          className={`btn sm ${source === s ? "on" : ""}`}
          onClick={() => set("atlas.fin.source", setSource)(s)}
          data-tip={s === "auto" ? "FMP for ≤5 periods, SEC XBRL beyond (free FMP plan caps at 5)" : s === "fmp" ? "FMP standardised statements (max 5 periods on free plan)" : "SEC XBRL — as reported in 10-K/10-Q, 10+ years"}
        >
          {s.toUpperCase()}
        </button>
      ))}
      {!isRatio && (
        <>
          <span className="muted">|</span>
          <button className={`btn sm ${yoy ? "on" : ""}`} onClick={() => setYoy((v) => !v)} data-tip="Show year-over-year % change (quarters vs same quarter last year)">
            YoY %
          </button>
          {!yoy &&
            ([
              [1e6, "M"],
              [1e9, "B"],
              [1, "×1"],
            ] as const).map(([v, l]) => (
              <button key={l} className={`btn sm ${scale === v ? "on" : ""}`} onClick={() => set("atlas.fin.scale", setScale)(v)} data-tip="Display units (EPS and ratios unaffected)">
                {l}
              </button>
            ))}
        </>
      )}
      <span style={{ marginLeft: "auto" }} />
      {data && (
        <span className="muted" data-tip={metaTip(data.meta)}>
          {data.source} {data.name ? `· ${data.name}` : ""} <Fresh meta={data.meta} />
        </span>
      )}
    </div>
  );

  if (loading && !data) return (<>{toolbar}<Loading what={`${ticker} ${st}`} /></>);
  if (error && !data) return (<>{toolbar}<ErrorBox error={error} what={`${ticker} ${st} statement`} /></>);
  if (!data) return toolbar;

  const cols: Col<StRow>[] = [
    {
      key: "label",
      label: isRatio ? "Ratio" : `Line item${yoy ? " (YoY %)" : scale !== 1 ? ` (${scale === 1e6 ? "millions" : "billions"})` : ""}`,
      kind: "text",
      width: 210,
      get: (r) => r.label,
      render: (r) => (
        <span className={r.computed ? "muted" : "label"} data-tip={r.computed ? `Computed: ${r.computed}` : undefined}>
          {r.label}
          {r.computed ? " ƒ" : ""}
        </span>
      ),
    },
    ...data.columns.map(
      (c, i): Col<StRow> => ({
        key: c.end,
        label: c.label,
        kind: "num",
        width: 104,
        headTip: `Period ending ${c.end}${c.filed ? `\nFiled ${c.filed}` : ""}`,
        get: (r) => (yoy ? r.yoy?.[i] : r.values[i]) ?? null,
        render: (r, dec) => {
          const v = yoy ? r.yoy?.[i] : r.values[i];
          const src = r.sources?.[i];
          const tip = `${r.label} · ${c.label} (${c.end})\n${r.computed ? `Computed: ${r.computed}\n` : ""}${src ? `Source: ${src}\n` : `Source: ${data.source}\n`}${metaTip(data.meta)}`;
          if (!isNum(v)) {
            const reason = yoy ? "needs this and the prior-year value" : r.na || "not reported";
            return <span className="na" data-tip={`N/A — ${reason}\n${tip}`}>N/A</span>;
          }
          if (yoy) return <span className={cls(v)} data-tip={tip}>{fmtPct(v, 1)}</span>;
          if (isRatio) return <span data-tip={tip}>{r.unit === "%" ? `${fmt(v, 1)}%` : `${fmt(v, 2)}x`}</span>;
          const perShare = PER_SHARE.has(r.key);
          const shown = perShare ? fmt(v, 2) : fmt(v / scale, scale === 1 ? 0 : dec);
          return <span className={v < 0 ? "down" : ""} data-tip={tip}>{shown}</span>;
        },
      }),
    ),
  ];

  return (
    <DataTable
      rows={data.rows}
      cols={cols}
      rowKey={(r) => r.key}
      filename={`${ticker}-${st}-${period}`}
      toolbar={
        <>
          {toolbar}
          {data.fmp_capped && <div className="muted pad">FMP free plan returns at most 5 periods — choose SEC or AUTO for 10 years.</div>}
        </>
      }
      footer={<span className="muted">ƒ = computed from reported lines · hover a cell for its XBRL concept / source</span>}
    />
  );
}
