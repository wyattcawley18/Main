import { type ReactElement, useEffect, useState } from "react";
import { post, put } from "../core/api";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtBig, fmtPct, fmtTime, metaTip } from "../core/format";
import { useStore } from "../core/store";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Section { title: string; items: Record<string, any>[]; error?: string; note?: string; meta?: any; movers?: string[]; errors?: Record<string, string> }
interface Brief { day: string; generated_at: string; trigger: string; holdings: string[]; watchlist: string[]; sections: Section[]; disclaimer: string }
interface Index { briefs: { day: string; generated_at: number; trigger: string }[]; config: { enabled: boolean; time: string } }

const num = (v: any, d = 2) => (v == null ? <span className="na">N/A</span> : fmt(v, d));
const pct = (v: any) => (v == null ? <span className="na">N/A</span> : <span className={cls(v)}>{fmtPct(v)}</span>);

export default function BRIEF({ panel }: FnProps) {
  const idx = useApi<Index>("/api/brief", 60000);
  const [day, setDay] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [cfg, setCfg] = useState<{ enabled: boolean; time: string } | null>(null);
  const latest = idx.data?.briefs[0]?.day ?? null;
  const cur = day ?? latest;
  const b = useApi<Brief>(cur ? `/api/brief/${cur}` : null);
  useEffect(() => { if (idx.data && !cfg) setCfg(idx.data.config); }, [idx.data]);
  const gen = async () => {
    setBusy(true);
    try { const r = await post<Brief>("/api/brief/generate", {}); setDay(r.day); idx.reload(); b.reload(); setMsg(null); }
    catch (e: any) { setMsg(e.message); }
    finally { setBusy(false); }
  };
  if (idx.loading && !idx.data) return <Loading what="briefs" />;
  if (idx.error && !idx.data) return <ErrorBox error={idx.error} what="briefs" />;
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="toolbar">
        <span className="label">MORNING BRIEF</span>
        <select className="inp" value={cur ?? ""} onChange={(e) => setDay(e.target.value)}>
          {(idx.data?.briefs ?? []).map((x) => <option key={x.day} value={x.day}>{x.day} ({x.trigger})</option>)}
        </select>
        <button className="btn sm on" onClick={gen} disabled={busy}>{busy ? "GENERATING…" : "GENERATE NOW"}</button>
        {cur && <a className="btn sm" href={`/api/brief/${cur}/print`} target="_blank" rel="noreferrer" data-tip="Opens a print-friendly page — use your browser's Print → Save as PDF">PRINT / PDF</a>}
        <span style={{ marginLeft: "auto" }} />
        {cfg && (
          <>
            <label><input type="checkbox" checked={cfg.enabled} onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })} /> auto on weekdays at</label>
            <input className="inp" style={{ width: 60 }} value={cfg.time} onChange={(e) => setCfg({ ...cfg, time: e.target.value })} />
            <span className="muted">New York time</span>
            <button className="btn sm" onClick={async () => { try { setCfg(await put("/api/brief/config", cfg)); setMsg("saved"); } catch (e: any) { setMsg(e.message); } }}>SAVE</button>
          </>
        )}
        {msg && <span className={msg === "saved" ? "up" : "down"}>{msg}</span>}
      </div>
      <div style={{ flex: 1, minHeight: 0, overflow: "auto" }} className="pad">
        {!cur && <div className="empty">No brief yet — press GENERATE NOW (it is also created automatically on weekdays at the set time while {document.title} is running).</div>}
        {b.loading && !b.data && <Loading what="brief" />}
        {b.data && <BriefView b={b.data} panel={panel} />}
      </div>
    </div>
  );
}

function BriefView({ b, panel }: { b: Brief; panel: number }) {
  const setTicker = useStore((s) => s.setTicker);
  const T = ({ s }: { s: string }) => <span className="label" style={{ cursor: "pointer" }} onClick={() => setTicker(panel, s)}>{s}</span>;
  return (
    <div>
      <div className="muted">Generated {fmtTime(b.generated_at, true)} ({b.trigger}). {b.disclaimer}</div>
      {b.sections.map((s) => (
        <div key={s.title} style={{ marginTop: 8 }}>
          <div className="section-h">{s.title.toUpperCase()}</div>
          {s.error ? <div className="na">N/A — {s.error}</div> : (
            <>
              {s.note && <div className="muted" style={{ fontSize: 11 }}>{s.note}</div>}
              {!s.items.length ? <div className="muted">Nothing to report.</div> : <SectionTable s={s} T={T} />}
            </>
          )}
        </div>
      ))}
    </div>
  );
}

function SectionTable({ s, T }: { s: Section; T: (p: { s: string }) => ReactElement }) {
  const t = s.title;
  const rows = s.items;
  if (t.startsWith("Global") || t.startsWith("FX")) {
    return (
      <table className="legs-table"><tbody>{rows.map((r, i) => (
        <tr key={i} data-tip={r.meta ? metaTip(r.meta) : r.error}>
          <td className="muted">{r.group}</td><td className="label">{r.name}</td><td className="num">{num(r.last)}</td><td className="num">{pct(r.change_pct)}</td>
          <td className="muted">{r.market_open === true ? "open" : r.market_open === false ? "closed" : ""} {r.meta ? `${r.meta.freshness ?? ""} ${fmtTime(r.meta.as_of, true)}` : r.error ?? ""}</td></tr>))}</tbody></table>
    );
  }
  if (t.startsWith("Treasury")) {
    return (
      <table className="legs-table" data-tip={metaTip(s.meta)}><tbody>{rows.map((r, i) => (
        <tr key={i}><td className="label">{r.name}</td><td className="num">{num(r.last)}{r.unit === "pp" ? " pp" : "%"}</td>
          <td className="num">{r.change_bp == null ? <span className="na">N/A</span> : <span className={cls(r.change_bp)}>{r.change_bp > 0 ? "+" : ""}{fmt(r.change_bp, 1)} bp</span>}</td>
          <td className="muted">{r.date}{r.prev_date ? ` vs ${r.prev_date}` : ""}{r.computed ? ` · computed ${r.computed}` : ""} · {s.meta?.source}</td></tr>))}</tbody></table>
    );
  }
  if (t.startsWith("My portfolio")) {
    return (
      <>
        {s.movers?.length ? <div><span className="muted">Biggest moves: </span>{s.movers.map((m) => <span key={m} style={{ marginRight: 8 }}><T s={m} /></span>)}</div> : null}
        <table className="legs-table"><thead><tr><th>Ticker</th><th /><th className="num">Last</th><th className="num">Day %</th><th className="num">Pre-mkt</th><th className="num">Pre %</th><th>Source</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.symbol}><td><T s={r.symbol} /></td><td className="muted">{r.group}</td><td className="num">{num(r.last)}</td><td className="num">{pct(r.change_pct)}</td>
              <td className="num">{num(r.pre_price)}</td><td className="num">{pct(r.pre_change_pct)}</td>
              <td className="muted" data-tip={r.meta ? metaTip(r.meta) : r.error}>{r.meta ? `${r.meta.source} · ${fmtTime(r.meta.as_of, true)}` : r.error}</td></tr>))}</tbody></table>
      </>
    );
  }
  if (t.startsWith("Earnings")) {
    return <table className="legs-table" data-tip={metaTip(s.meta)}><tbody>{rows.map((r, i) => (
      <tr key={i}><td>{r.date}{r.today ? " (TODAY)" : ""}</td><td><T s={r.symbol} /></td><td className="muted">{r.group}</td><td>{r.hour ?? "time not announced"}</td>
        <td className="num">EPS est {num(r.eps_est)}</td><td className="num">rev est {r.rev_est == null ? "N/A" : fmtBig(r.rev_est)}</td><td className="muted">Finnhub</td></tr>))}</tbody></table>;
  }
  if (t.startsWith("Economic")) {
    return <table className="legs-table" data-tip={metaTip(s.meta)}><tbody>{rows.map((r, i) => <tr key={i}><td className={r.major ? "label" : ""}>{r.release}</td><td className="muted">{r.date} · FRED</td></tr>)}</tbody></table>;
  }
  if (t.startsWith("Top news")) {
    return <table className="legs-table"><tbody>{rows.map((r, i) => (
      <tr key={i}><td><T s={r.symbol} /></td><td><a href={r.url} target="_blank" rel="noreferrer" className="label">{r.headline}</a></td><td className="muted">{r.source} · {fmtTime(r.time, true)}</td></tr>))}</tbody></table>;
  }
  if (t.startsWith("Insider")) {
    return <table className="legs-table"><tbody>{rows.map((r, i) => (
      <tr key={i}><td><T s={r.symbol} /></td><td>{r.kind}</td><td>{r.who}{r.role ? ` (${r.role})` : ""}</td>
        <td className="num">{r.kind === "13F change" ? `${r.change} ${fmt(r.share_change, 0)} sh (Q ${r.period})` : `${fmt(r.shares, 0)} sh @ ${fmt(r.price)} = $${fmtBig(r.value)}`}</td>
        <td className="muted">{r.source} · filed {r.filed}</td></tr>))}</tbody></table>;
  }
  return <table className="legs-table"><tbody>{rows.map((r, i) => <tr key={i}><td className="label">{r.title}</td><td>{r.message}</td><td className="muted">{fmtTime(r.at, true)}</td></tr>)}</tbody></table>;
}
