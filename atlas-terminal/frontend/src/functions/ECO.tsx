import { useEffect, useRef, useState } from "react";
import { ColorType, LineSeries, createChart, type Time } from "lightweight-charts";
import { chartColors } from "../core/chartTheme";
import { api, ApiError } from "../core/api";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtPct, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface Catalog {
  groups: { group: string; series: { id: string; title: string }[] }[];
}
interface Cal {
  rows: { date: string; release: string; release_id: number; major: boolean }[];
  meta: Meta;
  today: string;
}
interface Series {
  id: string;
  title: string | null;
  info: { units?: string; frequency?: string; seasonal_adjustment_short?: string; last_updated?: string; notes?: string } | null;
  info_error: string | null;
  observations: { date: string; value: number }[];
  last: { date: string; value: number };
  prev: { date: string; value: number } | null;
  chg: number | null;
  yoy_pct: number | null;
  meta: Meta;
}
interface Search {
  local: { id: string; title: string }[];
  remote: { id: string; title: string; frequency: string; units: string; last_updated: string }[] | null;
  remote_error?: string;
}

export default function ECO({ args }: FnProps) {
  const [tab, setTab] = useState<"cal" | "series">(args[0] ? "series" : "cal");
  const [sid, setSid] = useState<string>(args[0] || "CPIAUCSL");
  const [years, setYears] = useState(10);
  const [q, setQ] = useState("");
  const [search, setSearch] = useState<Search | null>(null);
  const [majorOnly, setMajorOnly] = useState(true);
  const catalog = useApi<Catalog>("/api/eco/catalog");
  const cal = useApi<Cal>(tab === "cal" ? "/api/eco/calendar" : null);
  const series = useApi<Series>(tab === "series" ? `/api/eco/series/${encodeURIComponent(sid)}?years=${years}` : null);
  const chartEl = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (args[0]) {
      setSid(args[0]);
      setTab("series");
    }
  }, [args]);

  useEffect(() => {
    const s = series.data;
    if (!s || !chartEl.current) return;
    const c = createChart(chartEl.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: chartColors().bg }, textColor: chartColors().text, fontFamily: "JetBrains Mono, Consolas, monospace", fontSize: 11 },
      grid: { vertLines: { color: chartColors().grid }, horzLines: { color: chartColors().grid } },
      rightPriceScale: { borderColor: chartColors().border },
      timeScale: { borderColor: chartColors().border },
    });
    const l = c.addSeries(LineSeries, { color: "#ffa62b", lineWidth: 2, title: s.id });
    l.setData(s.observations.map((o) => ({ time: o.date as Time, value: o.value })));
    c.timeScale().fitContent();
    return () => c.remove();
  }, [series.data]);

  const doSearch = async () => {
    if (q.trim().length < 2) return setSearch(null);
    try {
      setSearch(await api<Search>(`/api/eco/search?q=${encodeURIComponent(q.trim())}`));
    } catch (e) {
      setSearch({ local: [], remote: null, remote_error: (e as ApiError).message });
    }
  };

  const toolbar = (
    <div className="toolbar">
      <button className={`btn sm ${tab === "cal" ? "on" : ""}`} onClick={() => setTab("cal")}>RELEASE CALENDAR</button>
      <button className={`btn sm ${tab === "series" ? "on" : ""}`} onClick={() => setTab("series")}>FRED SERIES</button>
      {tab === "cal" && (
        <label><input type="checkbox" checked={majorOnly} onChange={(e) => setMajorOnly(e.target.checked)} /> major releases only</label>
      )}
      {tab === "series" && (
        <>
          <input className="inp" style={{ width: 170 }} placeholder="search series / FRED id ⏎" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => {
            if (e.key === "Enter") {
              if (/^[A-Za-z0-9_]{2,40}$/.test(q.trim()) && q.trim() === q.trim().toUpperCase()) {
                setSid(q.trim());
                setSearch(null);
              } else doSearch();
            }
          }} />
          {[2, 5, 10, 30].map((y) => (
            <button key={y} className={`btn sm ${years === y ? "on" : ""}`} onClick={() => setYears(y)}>{y}Y</button>
          ))}
        </>
      )}
    </div>
  );

  if (tab === "cal") {
    const rows = (cal.data?.rows || []).filter((r) => !majorOnly || r.major);
    return (
      <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
        {toolbar}
        {cal.loading && !cal.data && <Loading what="release calendar" />}
        {cal.error && !cal.data && (
          <>
            <ErrorBox error={cal.error} what="economic release calendar" />
            <div className="muted pad">The release calendar needs a free FRED API key (FRED_API_KEY in .env). The FRED SERIES tab works without one.</div>
          </>
        )}
        {cal.data && (
          <div className="pad" style={{ overflow: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse" }} data-tip={metaTip(cal.data.meta)}>
              <thead>
                <tr className="label"><td>Date</td><td>Release</td><td></td></tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className={r.date < cal.data!.today ? "muted" : r.date === cal.data!.today ? "label" : ""}>
                    <td>{r.date}{r.date === cal.data!.today ? " ◀ today" : ""}</td>
                    <td>{r.release}</td>
                    <td className="muted">{r.major ? "MAJOR" : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length && <div className="empty">No releases in range.</div>}
            <div className="muted">Release dates from the FRED release calendar (U.S. statistical agencies). Times of day are not provided by FRED.</div>
          </div>
        )}
      </div>
    );
  }

  const s = series.data;
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      {toolbar}
      <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
        <div style={{ width: 260, overflow: "auto", borderRight: "1px solid var(--line)" }} className="pad">
          {search && (
            <>
              <div className="section-h">SEARCH: {q}</div>
              {[...search.local, ...(search.remote || [])].map((r) => (
                <div key={r.id} className={`suggest-row ${r.id === sid ? "sel" : ""}`} onClick={() => setSid(r.id)} data-tip={r.id}>
                  <span className="k" style={{ minWidth: 0 }}>{r.id}</span> <span className="d">{r.title}</span>
                </div>
              ))}
              {search.remote === null && <div className="na" style={{ whiteSpace: "normal" }}>Remote search N/A — {search.remote_error}</div>}
            </>
          )}
          {catalog.data?.groups.map((g) => (
            <div key={g.group}>
              <div className="section-h">{g.group.toUpperCase()}</div>
              {g.series.map((x) => (
                <div key={x.id} className={`suggest-row ${x.id === sid ? "sel" : ""}`} onClick={() => setSid(x.id)} data-tip={`FRED id ${x.id}`}>
                  <span className="d">{x.title}</span>
                </div>
              ))}
            </div>
          ))}
        </div>
        <div style={{ flex: 1, display: "flex", flexDirection: "column", minWidth: 0 }}>
          {series.loading && !s && <Loading what={sid} />}
          {series.error && !s && <ErrorBox error={series.error} what={`FRED series ${sid}`} />}
          {s && (
            <>
              <div className="pad" style={{ borderBottom: "1px solid var(--line)" }}>
                <span className="label" style={{ fontWeight: 700 }}>{s.title || s.id}</span> <span className="muted">({s.id})</span>
                <div style={{ display: "flex", gap: 18, flexWrap: "wrap", marginTop: 2 }} data-tip={metaTip(s.meta)}>
                  <span>Latest <b className="label">{fmt(s.last.value, 3)}</b> <span className="muted">({s.last.date})</span></span>
                  <span>Chg vs prior <span className={cls(s.chg)}>{s.chg == null ? "N/A" : fmt(s.chg, 3)}</span></span>
                  <span>YoY <span className={cls(s.yoy_pct)}>{s.yoy_pct == null ? "N/A" : fmtPct(s.yoy_pct)}</span></span>
                  <span className="muted">{s.info ? `${s.info.units ?? ""} · ${s.info.frequency ?? ""} · ${s.info.seasonal_adjustment_short ?? ""} · updated ${s.info.last_updated?.slice(0, 10) ?? "N/A"}` : `units/metadata N/A — ${s.info_error}`}</span>
                  <Fresh meta={s.meta} />
                </div>
              </div>
              <div ref={chartEl} style={{ flex: 1, minHeight: 0, position: "relative" }} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
