import { useApi, useLiveQuotes } from "../core/hooks";
import type { Field, Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh, MV, Val, type Kind } from "../components/Val";
import { cls, fmt, fmtChg, fmtPct, metaTip } from "../core/format";
import type { FnProps } from ".";

interface QResp {
  symbol: string;
  name: string | null;
  currency: string | null;
  exchange: string | null;
  market_state: string | null;
  fields: Record<string, Field>;
  primary_meta: Meta | null;
  primary_error: string | null;
}

const LEFT: [string, string, Kind][] = [
  ["open", "Open", "price"],
  ["high", "Day High", "price"],
  ["low", "Day Low", "price"],
  ["prev_close", "Prev Close", "price"],
  ["vwap", "VWAP (session)", "price"],
  ["high_52w", "52W High", "price"],
  ["low_52w", "52W Low", "price"],
];
const RIGHT: [string, string, Kind][] = [
  ["volume", "Volume", "int"],
  ["avg_volume_3m", "Avg Volume (3M)", "int"],
  ["avg_volume_10d", "Avg Volume (10D)", "int"],
  ["vol_vs_avg", "Volume vs Avg", "ratio"],
  ["market_cap", "Market Cap", "big"],
];

export default function Q({ ticker }: FnProps) {
  const { data, error, loading } = useApi<QResp>(ticker ? `/api/q/${encodeURIComponent(ticker)}` : null, 30000);
  const live = useLiveQuotes(ticker ? [ticker] : []);
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} quote`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} quote`} />;
  if (!data) return null;
  const f = data.fields;
  const lq = live[ticker];
  // live stream wins for last/change when newer
  const useLive = lq?.data && lq.meta && (!f.last?.t || (lq.meta.as_of || "") >= (f.last.t || ""));
  const last = useLive ? lq!.data!.last : (f.last?.v as number | null);
  const chg = useLive ? lq!.data!.change : (f.change?.v as number | null);
  const pct = useLive ? lq!.data!.change_pct : (f.change_pct?.v as number | null);
  const meta: Meta | null = useLive ? lq!.meta! : f.last?.src ? { source: f.last.src, freshness: f.last.fr!, as_of: f.last.t, delay_min: f.last.dm, fetched_at: f.last.t || "" } : null;
  const spread = typeof f.bid?.v === "number" && typeof f.ask?.v === "number" ? (f.ask.v as number) - (f.bid.v as number) : null;
  const dayPos = typeof f.high?.v === "number" && typeof f.low?.v === "number" && last != null && (f.high.v as number) > (f.low.v as number) ? (last - (f.low.v as number)) / ((f.high.v as number) - (f.low.v as number)) : null;
  return (
    <div className="pad">
      <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
        <span className="label" style={{ fontWeight: 700 }}>{data.symbol}</span>
        <span className="muted">{data.name}</span>
        <span className="muted">{data.exchange}</span>
        <span className="muted">{data.currency}</span>
        {data.market_state && <span className="muted">· {data.market_state}</span>}
      </div>
      <div style={{ display: "flex", gap: 14, alignItems: "baseline", margin: "4px 0 6px" }}>
        <span className="big-price" data-tip={metaTip(meta)}>{fmt(last)}</span>
        <span className={cls(chg)} style={{ fontSize: 16 }} data-tip={metaTip(meta)}>
          {fmtChg(chg)} ({fmtPct(pct)})
        </span>
        <Fresh meta={meta} />
      </div>
      {data.primary_error && <div className="muted" style={{ marginBottom: 4 }}>Primary quote source unavailable: {data.primary_error}</div>}
      <div className="grid-2">
        <div>
          <div className="section-h">BID / ASK</div>
          <div className="kv">
            <span className="k">Bid</span>
            <span className="v">
              <Val f={f.bid} kind="price" /> <span className="muted">x</span> <Val f={f.bid_size} kind="int" />
            </span>
            <span className="k">Ask</span>
            <span className="v">
              <Val f={f.ask} kind="price" /> <span className="muted">x</span> <Val f={f.ask_size} kind="int" />
            </span>
            <span className="k">Spread</span>
            <span className="v">
              <MV v={spread} meta={null} kind="price" na="needs both bid and ask" />
            </span>
          </div>
          <div className="section-h">SESSION</div>
          <div className="kv">
            {LEFT.map(([k, label, kind]) => (
              <Row key={k} label={label}>
                <Val f={f[k]} kind={kind} />
              </Row>
            ))}
          </div>
        </div>
        <div>
          <div className="section-h">VOLUME</div>
          <div className="kv">
            {RIGHT.map(([k, label, kind]) => (
              <Row key={k} label={label}>
                {k === "vol_vs_avg" && f[k]?.v != null ? <span data-tip={`${f[k].note}\nSource: ${f[k].src}`}>{fmt(f[k].v as number, 2)}x</span> : <Val f={f[k]} kind={kind} />}
              </Row>
            ))}
          </div>
          {dayPos !== null && (
            <div style={{ marginTop: 8 }} data-tip="Last price within today's low–high range">
              <div className="muted">DAY RANGE</div>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <span className="muted">{fmt(f.low?.v as number)}</span>
                <div style={{ flex: 1, position: "relative", height: 8, background: "var(--bg-3)", border: "1px solid var(--line-2)" }}>
                  <div style={{ position: "absolute", left: `calc(${dayPos * 100}% - 3px)`, top: -2, width: 6, height: 10, background: "var(--amber)" }} />
                </div>
                <span className="muted">{fmt(f.high?.v as number)}</span>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <span className="k">{label}</span>
      <span className="v">{children}</span>
    </>
  );
}
