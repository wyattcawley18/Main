import { useEffect, useMemo, useRef, useState } from "react";
import {
  AreaSeries,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type MouseEventParams,
  type SeriesType,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { chartColors } from "../core/chartTheme";
import { api, ApiError } from "../core/api";
import { isSpan } from "../core/commands";
import { fmt, fmtInt, fmtPct, metaTip } from "../core/format";
import { bollinger, ema, macd, normalizePct, rsi, sma } from "../core/indicators";
import type { Bar, Meta, Sourced } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import { useStore } from "../core/store";
import type { FnProps } from ".";

type Hist = Sourced<{ interval: string; bars: Bar[]; gmtoffset?: number | null; span: string }>;
const SPANS = ["1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "MAX"];
const IND = ["VOL", "SMA20", "SMA50", "SMA200", "EMA20", "BB", "RSI", "MACD"] as const;
type Ind = (typeof IND)[number];
const CMP_COLORS = ["#3fd0e0", "#e05ce0", "#f2e94e", "#4c8dff", "#ff8c69"];
const C = { up: "#22d36b", down: "#ff4545", amber: "#ffa62b", text: "#8a949e", grid: "#11161b" };

interface Trend {
  t1: Time;
  p1: number;
  t2: Time;
  p2: number;
}

function loadJSON<T>(k: string, d: T): T {
  try {
    const v = localStorage.getItem(k);
    return v ? (JSON.parse(v) as T) : d;
  } catch {
    return d;
  }
}
function saveJSON(k: string, v: unknown) {
  try {
    localStorage.setItem(k, JSON.stringify(v));
  } catch {
    /* ignore */
  }
}

function toTime(b: Bar, intraday: boolean, off: number): Time {
  if (intraday) return (b.t + off) as UTCTimestamp;
  return (b.d ?? new Date(b.t * 1000).toISOString().slice(0, 10)) as Time;
}

export default function CH({ ticker, args, panel }: FnProps) {
  const navigate = useStore((s) => s.navigate);
  const argSpan = args.find(isSpan);
  const argCmp = args.filter((a) => !isSpan(a) && a !== "VS").slice(0, 5);
  const [span, setSpanState] = useState<string>(argSpan || loadJSON("atlas.ch.span", "1Y"));
  const [type, setType] = useState<"candle" | "line" | "area">(loadJSON("atlas.ch.type", "candle"));
  const [ind, setInd] = useState<Ind[]>(loadJSON("atlas.ch.ind", ["VOL", "SMA50"]));
  const [cmp, setCmp] = useState<string[]>(argCmp);
  const [cmpInput, setCmpInput] = useState("");
  const [drawing, setDrawing] = useState(false);
  const [data, setData] = useState<Record<string, Hist>>({});
  const [errors, setErrors] = useState<Record<string, ApiError>>({});
  const [loading, setLoading] = useState(true);
  const host = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const mainRef = useRef<ISeriesApi<SeriesType> | null>(null);
  const pending = useRef<{ t: Time; p: number } | null>(null);
  const trendKey = `atlas.trend.${ticker}.${["1D", "5D", "1M"].includes(span) ? "i" : "d"}`;
  const [trends, setTrends] = useState<Trend[]>(() => loadJSON(trendKey, []));

  useEffect(() => setTrends(loadJSON(trendKey, [])), [trendKey]);
  useEffect(() => saveJSON("atlas.ch.type", type), [type]);
  useEffect(() => saveJSON("atlas.ch.ind", ind), [ind]);

  const setSpan = (s: string) => {
    setSpanState(s);
    saveJSON("atlas.ch.span", s);
  };
  useEffect(() => {
    if (argSpan) setSpanState(argSpan);
  }, [argSpan]);

  const symbols = useMemo(() => (ticker ? [ticker, ...cmp.filter((c) => c !== ticker)] : []), [ticker, cmp]);
  const intraday = ["1D", "5D", "1M"].includes(span);

  // ---------------------------------------------------------------- load data
  useEffect(() => {
    let alive = true;
    setLoading(true);
    const load = () =>
      Promise.all(
        symbols.map((s) =>
          api<Hist>(`/api/history/${encodeURIComponent(s)}?span=${span}`)
            .then((h) => [s, h, null] as const)
            .catch((e: ApiError) => [s, null, e] as const),
        ),
      ).then((res) => {
        if (!alive) return;
        const d: Record<string, Hist> = {};
        const e: Record<string, ApiError> = {};
        for (const [s, h, err] of res) {
          if (h) d[s] = h;
          if (err) e[s] = err;
        }
        setData(d);
        setErrors(e);
        setLoading(false);
      });
    load();
    const t = intraday ? setInterval(load, 60000) : undefined;
    return () => {
      alive = false;
      if (t) clearInterval(t);
    };
  }, [symbols.join(","), span]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---------------------------------------------------------------- build chart
  useEffect(() => {
    const el = host.current;
    const main = ticker ? data[ticker] : undefined;
    if (!el || !main || !main.data.bars.length) return;
    const off = main.data.gmtoffset || 0;
    const chart = createChart(el, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: chartColors().bg }, textColor: chartColors().text, fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 11, panes: { separatorColor: chartColors().border } },
      grid: { vertLines: { color: chartColors().grid }, horzLines: { color: chartColors().grid } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: chartColors().border },
      timeScale: { borderColor: chartColors().border, timeVisible: intraday, secondsVisible: false, rightOffset: 3 },
    });
    chartRef.current = chart;
    const bars = main.data.bars;
    const closes = bars.map((b) => b.c);
    const times = bars.map((b) => toTime(b, intraday, off));
    const comparing = symbols.length > 1;

    let mainSeries: ISeriesApi<SeriesType>;
    if (comparing) {
      mainSeries = chart.addSeries(LineSeries, { color: C.amber, lineWidth: 2, priceFormat: { type: "custom", formatter: (v: number) => `${v.toFixed(2)}%` }, title: ticker! });
      const pct = normalizePct(closes);
      mainSeries.setData(times.map((t, i) => ({ time: t, value: pct[i] })));
      symbols.slice(1).forEach((s, k) => {
        const h = data[s];
        if (!h) return;
        const o = h.data.gmtoffset || 0;
        const p = normalizePct(h.data.bars.map((b) => b.c));
        const ser = chart.addSeries(LineSeries, { color: CMP_COLORS[k % CMP_COLORS.length], lineWidth: 2, title: s, priceFormat: { type: "custom", formatter: (v: number) => `${v.toFixed(2)}%` } });
        const seen = new Set<string>();
        ser.setData(
          h.data.bars
            .map((b, i) => ({ time: toTime(b, intraday, o), value: p[i] }))
            .filter((x) => (seen.has(String(x.time)) ? false : (seen.add(String(x.time)), true))),
        );
      });
    } else if (type === "candle") {
      mainSeries = chart.addSeries(CandlestickSeries, { upColor: C.up, downColor: C.down, borderUpColor: C.up, borderDownColor: C.down, wickUpColor: C.up, wickDownColor: C.down });
      mainSeries.setData(bars.map((b, i) => ({ time: times[i], open: b.o ?? b.c, high: b.h ?? b.c, low: b.l ?? b.c, close: b.c })));
    } else if (type === "line") {
      mainSeries = chart.addSeries(LineSeries, { color: C.amber, lineWidth: 2 });
      mainSeries.setData(bars.map((b, i) => ({ time: times[i], value: b.c })));
    } else {
      mainSeries = chart.addSeries(AreaSeries, { lineColor: C.amber, topColor: "rgba(255,166,43,0.35)", bottomColor: "rgba(255,166,43,0.02)", lineWidth: 2 });
      mainSeries.setData(bars.map((b, i) => ({ time: times[i], value: b.c })));
    }
    mainRef.current = mainSeries;

    const line = (vals: (number | null)[], color: string, pane = 0, width = 1) => {
      const s = chart.addSeries(LineSeries, { color, lineWidth: width as 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, pane);
      s.setData(vals.map((v, i) => (v === null ? { time: times[i] } : { time: times[i], value: v })));
      return s;
    };

    let vol: ISeriesApi<"Histogram"> | null = null;
    if (!comparing) {
      if (ind.includes("VOL") && bars.some((b) => b.v)) {
        vol = chart.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
        chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
        vol.setData(bars.map((b, i) => ({ time: times[i], value: b.v ?? 0, color: i && b.c < bars[i - 1].c ? "rgba(255,69,69,0.45)" : "rgba(34,211,107,0.45)" })));
      }
      if (ind.includes("SMA20")) line(sma(closes, 20), "#3fd0e0");
      if (ind.includes("SMA50")) line(sma(closes, 50), "#f2e94e");
      if (ind.includes("SMA200")) line(sma(closes, 200), "#e05ce0");
      if (ind.includes("EMA20")) line(ema(closes, 20), "#4c8dff");
      if (ind.includes("BB")) {
        const b = bollinger(closes, 20, 2);
        line(b.upper, "#8a949e");
        line(b.mid, "#5d6670");
        line(b.lower, "#8a949e");
      }
      let pane = 1;
      if (ind.includes("RSI")) {
        const r = line(rsi(closes, 14), "#e05ce0", pane, 1);
        r.createPriceLine({ price: 70, color: "#5d3a3a", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "" });
        r.createPriceLine({ price: 30, color: "#3a5d45", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: "" });
        pane++;
      }
      if (ind.includes("MACD")) {
        const m = macd(closes);
        const h = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, pane);
        h.setData(m.hist.map((v, i) => (v === null ? { time: times[i] } : { time: times[i], value: v, color: v >= 0 ? "rgba(34,211,107,0.6)" : "rgba(255,69,69,0.6)" })));
        line(m.line, "#4c8dff", pane);
        line(m.signal, "#ffa62b", pane);
        pane++;
      }
      const panes = chart.panes();
      panes.forEach((p, i) => p.setStretchFactor(i === 0 ? 3 : 1));
    }

    // trendlines
    for (const tr of trends) {
      const s = chart.addSeries(LineSeries, { color: "#ffc266", lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      const pts = [
        { time: tr.t1, value: tr.p1 },
        { time: tr.t2, value: tr.p2 },
      ].sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
      if (pts[0].time !== pts[1].time) s.setData(pts);
    }

    chart.timeScale().fitContent();

    const ro = readout.current;
    const byTime = new Map(times.map((t, i) => [String(t), bars[i]]));
    const fmtT = (t: Time) => (typeof t === "number" ? new Date(t * 1000).toISOString().replace("T", " ").slice(0, 16) : String(t));
    const writeReadout = (t: Time | undefined, extra?: Map<ISeriesApi<SeriesType>, unknown>) => {
      if (!ro) return;
      if (t === undefined) {
        const b = bars[bars.length - 1];
        t = times[times.length - 1];
        ro.innerHTML = readoutHTML(ticker!, fmtT(t), b, comparing);
        return;
      }
      const b = byTime.get(String(t));
      if (comparing && extra) {
        const parts: string[] = [];
        extra.forEach((v: any, s) => {
          const title = (s.options() as any).title;
          if (title && v && typeof v.value === "number") parts.push(`<b>${title}</b> ${fmtPct(v.value)}`);
        });
        ro.innerHTML = `${fmtT(t)}  ${parts.join("  ")}`;
      } else if (b) ro.innerHTML = readoutHTML(ticker!, fmtT(t), b, false);
    };
    writeReadout(undefined);
    const onMove = (p: MouseEventParams) => writeReadout(p.time, p.seriesData as any);
    chart.subscribeCrosshairMove(onMove);

    const onClick = (p: MouseEventParams) => {
      if (!drawingRef.current || !p.time || !p.point) return;
      const price = mainSeries.coordinateToPrice(p.point.y);
      if (price === null) return;
      if (!pending.current) pending.current = { t: p.time, p: price };
      else {
        const tr: Trend = { t1: pending.current.t, p1: pending.current.p, t2: p.time, p2: price };
        pending.current = null;
        setTrends((ts) => {
          const n = [...ts, tr];
          saveJSON(trendKey, n);
          return n;
        });
      }
    };
    chart.subscribeClick(onClick);
    return () => {
      chart.unsubscribeCrosshairMove(onMove);
      chart.unsubscribeClick(onClick);
      chart.remove();
      chartRef.current = null;
    };
  }, [data, type, ind, trends, ticker, intraday]); // eslint-disable-line react-hooks/exhaustive-deps

  const drawingRef = useRef(drawing);
  useEffect(() => {
    drawingRef.current = drawing;
    pending.current = null;
  }, [drawing]);

  if (!ticker) return null;
  const main = data[ticker];
  const mainErr = errors[ticker];

  const toggle = (i: Ind) => setInd((cur) => (cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i]));
  const addCmp = () => {
    const s = cmpInput.trim().toUpperCase();
    if (!s || cmp.includes(s) || s === ticker) return setCmpInput("");
    const next = [...cmp, s].slice(0, 5);
    setCmp(next);
    setCmpInput("");
    navigate(panel, { args: [span, ...next] }, { propagate: false });
  };

  return (
    <div className="chart-wrap">
      <div className="toolbar">
        {SPANS.map((s) => (
          <button key={s} className={`btn sm ${span === s ? "on" : ""}`} onClick={() => setSpan(s)}>
            {s}
          </button>
        ))}
        <span className="muted">|</span>
        {(["candle", "line", "area"] as const).map((t) => (
          <button key={t} className={`btn sm ${type === t ? "on" : ""}`} onClick={() => setType(t)} disabled={symbols.length > 1} data-tip={symbols.length > 1 ? "Comparison mode uses % lines" : undefined}>
            {t.toUpperCase()}
          </button>
        ))}
        <span className="muted">|</span>
        {IND.map((i) => (
          <button key={i} className={`btn sm ${ind.includes(i) ? "on" : ""}`} onClick={() => toggle(i)} disabled={symbols.length > 1}>
            {i}
          </button>
        ))}
        <span className="muted">|</span>
        <input
          className="inp"
          style={{ width: 70 }}
          placeholder="+CMP"
          value={cmpInput}
          onChange={(e) => setCmpInput(e.target.value.toUpperCase())}
          onKeyDown={(e) => e.key === "Enter" && addCmp()}
          data-tip="Add a comparison ticker (up to 5); chart switches to % change"
        />
        {cmp.map((c, k) => (
          <button
            key={c}
            className="btn sm"
            style={{ color: CMP_COLORS[k % 5] }}
            onClick={() => {
              const next = cmp.filter((x) => x !== c);
              setCmp(next);
              navigate(panel, { args: [span, ...next] }, { propagate: false });
            }}
            data-tip={errors[c] ? `N/A — ${errors[c].message}` : "Remove comparison"}
          >
            {c} {errors[c] ? "N/A" : "×"}
          </button>
        ))}
        <span className="muted">|</span>
        <button className={`btn sm ${drawing ? "on" : ""}`} onClick={() => setDrawing((d) => !d)} data-tip="Trendline: click two points on the chart">
          ╱ DRAW
        </button>
        {trends.length > 0 && (
          <>
            <button
              className="btn sm"
              onClick={() =>
                setTrends((t) => {
                  const n = t.slice(0, -1);
                  saveJSON(trendKey, n);
                  return n;
                })
              }
            >
              UNDO
            </button>
            <button
              className="btn sm"
              onClick={() => {
                saveJSON(trendKey, []);
                setTrends([]);
              }}
            >
              CLEAR
            </button>
          </>
        )}
        <span style={{ marginLeft: "auto" }} />
        {main && (
          <span className="muted" data-tip={metaTip(main.meta as Meta)}>
            {main.meta.source} · {main.data.interval} <Fresh meta={main.meta} />
          </span>
        )}
      </div>
      {loading && !main && <Loading what={`${ticker} ${span} history`} />}
      {mainErr && !main && <ErrorBox error={mainErr} what={`${ticker} price history`} />}
      {main && main.data.bars.length === 0 && <div className="empty">No bars in this span.</div>}
      <div className={`chart-host ${drawing ? "drawing" : ""}`} ref={host} style={{ display: main ? undefined : "none" }}>
        <div className="readout" ref={readout} />
      </div>
    </div>
  );
}

function readoutHTML(sym: string, t: string, b: Bar, comparing: boolean) {
  if (comparing) return `<b>${sym}</b> ${t}`;
  const chg = b.o ? ((b.c - b.o) / b.o) * 100 : null;
  return `<b>${sym}</b> ${t}  O <b>${fmt(b.o)}</b> H <b>${fmt(b.h)}</b> L <b>${fmt(b.l)}</b> C <b>${fmt(b.c)}</b> ${chg !== null ? fmtPct(chg) : ""}  V <b>${fmtInt(b.v)}</b>`;
}
