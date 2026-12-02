import { useEffect, useRef } from "react";
import { ColorType, LineSeries, createChart, createYieldCurveChart, type Time } from "lightweight-charts";
import { chartColors } from "../core/chartTheme";
import { useApi } from "../core/hooks";
import { cls, fmt, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

type Curve = { date: string; yields: Record<string, number | null> };
interface Resp {
  tenors: { label: string; years: number }[];
  latest: Curve;
  overlays: Record<"1W" | "1M" | "1Y", Curve | null>;
  spread_2s10s: { date: string; value: number }[];
  meta: Meta;
  partial: string | null;
}

const COLORS = { latest: "#ffa62b", "1W": "#3fd0e0", "1M": "#e05ce0", "1Y": "#8a949e" } as const;
const BASE_OPTS = {
  autoSize: true,
  layout: { background: { type: ColorType.Solid, color: chartColors().bg }, textColor: chartColors().text, fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 11 },
  grid: { vertLines: { color: chartColors().grid }, horzLines: { color: chartColors().grid } },
  rightPriceScale: { borderColor: chartColors().border },
};

// x-axis unit = months (the chart's native resolution); the 1.5-month bill is shown in the table only
const toMonths = (years: number) => years * 12;

export default function CRV(_: FnProps) {
  const { data, error, loading } = useApi<Resp>("/api/crv", 30 * 60 * 1000);
  const curveEl = useRef<HTMLDivElement>(null);
  const spreadEl = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!data || !curveEl.current || !spreadEl.current) return;
    const c = createYieldCurveChart(curveEl.current, {
      ...BASE_OPTS,
      yieldCurve: { baseResolution: 1, minimumTimeRange: 360, startTimeRange: 0 },
      timeScale: { borderColor: chartColors().border },
    });
    const add = (curve: Curve | null, color: string, width: number, title: string) => {
      if (!curve) return;
      const s = c.addSeries(LineSeries, { color, lineWidth: width as 1, title, lastValueVisible: false, priceLineVisible: false, pointMarkersVisible: true });
      s.setData(
        data.tenors
          .filter((t) => curve.yields[t.label] != null && Number.isInteger(Math.round(toMonths(t.years) * 1000) / 1000))
          .map((t) => ({ time: Math.round(toMonths(t.years)), value: curve.yields[t.label]! })),
      );
    };
    add(data.overlays["1Y"], COLORS["1Y"], 1, "1Y ago");
    add(data.overlays["1M"], COLORS["1M"], 1, "1M ago");
    add(data.overlays["1W"], COLORS["1W"], 1, "1W ago");
    add(data.latest, COLORS.latest, 3, data.latest.date);
    c.timeScale().fitContent();

    const sc = createChart(spreadEl.current, { ...BASE_OPTS, timeScale: { borderColor: chartColors().border } });
    const ss = sc.addSeries(LineSeries, { color: "#ffa62b", lineWidth: 2, title: "2s10s (pp)" });
    ss.setData(data.spread_2s10s.map((p) => ({ time: p.date as Time, value: p.value })));
    ss.createPriceLine({ price: 0, color: "#5d6670", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "" });
    sc.timeScale().fitContent();
    return () => {
      c.remove();
      sc.remove();
    };
  }, [data]);

  if (loading && !data) return <Loading what="Treasury yield curve" />;
  if (error && !data) return <ErrorBox error={error} what="Treasury yield curve" />;
  if (!data) return null;
  const spreadNow = data.spread_2s10s[data.spread_2s10s.length - 1];
  const tip = metaTip(data.meta);
  const bp = (a: number | null | undefined, b: number | null | undefined) => (a == null || b == null ? null : Math.round((a - b) * 100));
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <span className="label">US TREASURY PAR YIELD CURVE</span>
        {(["latest", "1W", "1M", "1Y"] as const).map((k) => (
          <span key={k} style={{ color: COLORS[k] }}>
            ■ {k === "latest" ? data.latest.date : `${k} ago (${data.overlays[k]?.date ?? "N/A"})`}
          </span>
        ))}
        <span style={{ marginLeft: "auto" }} />
        <span className="muted" data-tip={tip}>
          {data.meta.source} <Fresh meta={data.meta} />
        </span>
      </div>
      <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
        <div style={{ flex: 3, display: "flex", flexDirection: "column", minWidth: 0 }}>
          <div ref={curveEl} style={{ flex: 3, minHeight: 0, position: "relative" }} />
          <div className="muted" style={{ padding: "2px 6px", borderTop: "1px solid var(--line)" }}>
            2s10s SPREAD (10Y − 2Y, percentage points) · now{" "}
            <span className={cls(spreadNow?.value)} data-tip={tip}>{spreadNow ? `${fmt(spreadNow.value, 2)} pp (${Math.round(spreadNow.value * 100)} bp)` : "N/A"}</span>
            {spreadNow && spreadNow.value < 0 ? " · INVERTED" : ""}
          </div>
          <div ref={spreadEl} style={{ flex: 2, minHeight: 0, position: "relative" }} />
        </div>
        <div style={{ flex: 2, overflow: "auto", borderLeft: "1px solid var(--line)" }} className="pad">
          <table style={{ width: "100%", borderCollapse: "collapse" }} data-tip={tip}>
            <thead>
              <tr className="label">
                <td>Tenor</td>
                <td className="num">Yield %</td>
                <td className="num">Δ1W bp</td>
                <td className="num">Δ1M bp</td>
                <td className="num">Δ1Y bp</td>
              </tr>
            </thead>
            <tbody>
              {data.tenors.map((t) => {
                const v = data.latest.yields[t.label];
                const d1w = bp(v, data.overlays["1W"]?.yields[t.label]);
                const d1m = bp(v, data.overlays["1M"]?.yields[t.label]);
                const d1y = bp(v, data.overlays["1Y"]?.yields[t.label]);
                return (
                  <tr key={t.label}>
                    <td className="label">{t.label}</td>
                    <td className="num">{v == null ? <span className="na">N/A</span> : fmt(v, 2)}</td>
                    <td className={`num ${cls(d1w)}`}>{d1w == null ? "N/A" : d1w}</td>
                    <td className={`num ${cls(d1m)}`}>{d1m == null ? "N/A" : d1m}</td>
                    <td className={`num ${cls(d1y)}`}>{d1y == null ? "N/A" : d1y}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {data.partial && <div className="muted">Note: {data.partial}</div>}
        </div>
      </div>
    </div>
  );
}
