import { useApi } from "../core/hooks";
import type { Field, Meta } from "../core/types";
import { ErrorBox, Loading } from "../components/Status";
import { Val, type Kind } from "../components/Val";
import { useLiveQuotes } from "../core/hooks";
import { cls, fmt, fmtChg, fmtPct, metaTip } from "../core/format";
import type { FnProps } from ".";

interface DesResp {
  symbol: string;
  fields: Record<string, Field>;
  sources: Record<string, Meta | { error: string }>;
}

const ROWS: [string, string, Kind][] = [
  ["market_cap", "Market Cap", "big"],
  ["enterprise_value", "Enterprise Value", "big"],
  ["pe", "P/E (TTM)", "ratio"],
  ["pb", "P/B", "ratio"],
  ["ev_ebitda", "EV/EBITDA", "ratio"],
  ["div_yield", "Dividend Yield", "pctu"],
  ["beta", "Beta", "ratio"],
  ["high_52w", "52W High", "price"],
  ["low_52w", "52W Low", "price"],
  ["shares_out", "Shares Out", "big"],
  ["float", "Float", "big"],
  ["next_earnings", "Next Earnings", "text"],
];

const INFO: [string, string, Kind][] = [
  ["sector", "Sector", "text"],
  ["industry", "Industry", "text"],
  ["category", "Fund Category", "text"],
  ["employees", "Employees", "int"],
  ["hq", "Headquarters", "text"],
  ["ceo", "CEO", "text"],
  ["exchange", "Exchange", "text"],
  ["ipo_date", "IPO Date", "text"],
  ["total_assets", "Total Assets (fund)", "big"],
  ["website", "Website", "text"],
];

export default function DES({ ticker }: FnProps) {
  const { data, error, loading } = useApi<DesResp>(ticker ? `/api/des/${encodeURIComponent(ticker)}` : null);
  const live = useLiveQuotes(ticker ? [ticker] : []);
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} overview`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} overview`} />;
  if (!data) return null;
  const f = data.fields;
  const q = live[ticker];
  const range = (() => {
    const hi = f.high_52w?.v as number | null;
    const lo = f.low_52w?.v as number | null;
    const last = q?.data?.last;
    if (hi == null || lo == null || last == null || hi <= lo) return null;
    return Math.max(0, Math.min(1, (last - lo) / (hi - lo)));
  })();
  const isFund = !!f.category?.v || f.is_etf?.v === true;
  return (
    <div className="pad">
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <span className="label" style={{ fontSize: 15, fontWeight: 700 }}>
          <Val f={f.name} kind="text" />
        </span>
        <span className="muted">{data.symbol}</span>
        {q?.data && (
          <span data-tip={metaTip(q.meta)}>
            <span className="label" style={{ fontSize: 15 }}>{fmt(q.data.last)}</span>{" "}
            <span className={cls(q.data.change)}>
              {fmtChg(q.data.change)} ({fmtPct(q.data.change_pct)})
            </span>
          </span>
        )}
        <span className="muted">
          <Val f={f.currency} kind="text" />
        </span>
      </div>
      <div className="grid-2" style={{ marginTop: 6 }}>
        <div>
          <div className="section-h">PROFILE</div>
          <div className="kv">
            {INFO.filter(([k]) => !(isFund && ["employees", "ceo", "hq"].includes(k) && f[k]?.v == null)).filter(([k]) => !(!isFund && ["category", "total_assets"].includes(k))).map(([k, label, kind]) => (
              <FragmentRow key={k} label={label}>
                {k === "website" && f[k]?.v ? (
                  <a href={String(f[k].v)} target="_blank" rel="noreferrer" data-tip={`Source: ${f[k].src}`}>
                    {String(f[k].v).replace(/^https?:\/\//, "")}
                  </a>
                ) : (
                  <Val f={f[k]} kind={kind} />
                )}
              </FragmentRow>
            ))}
          </div>
        </div>
        <div>
          <div className="section-h">VALUATION & SHARES</div>
          <div className="kv">
            {ROWS.map(([k, label, kind]) => (
              <FragmentRow key={k} label={label}>
                <Val f={f[k]} kind={kind} />
                {k === "next_earnings" && f[k]?.note ? <span className="muted"> {f[k].note}</span> : null}
              </FragmentRow>
            ))}
          </div>
          {range !== null && (
            <div style={{ marginTop: 6 }} data-tip={`Last price position within the 52-week range: ${(range * 100).toFixed(0)}%`}>
              <div className="muted">52W RANGE POSITION</div>
              <div style={{ position: "relative", height: 8, background: "var(--bg-3)", border: "1px solid var(--line-2)" }}>
                <div style={{ position: "absolute", left: `calc(${range * 100}% - 3px)`, top: -2, width: 6, height: 10, background: "var(--amber)" }} />
              </div>
            </div>
          )}
        </div>
      </div>
      <div className="section-h">DESCRIPTION</div>
      <div className="desc" data-tip={f.description?.src ? `Source: ${f.description.src}` : undefined}>
        {f.description?.v ? String(f.description.v) : <Val f={f.description} kind="text" />}
      </div>
    </div>
  );
}

function FragmentRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <span className="k">{label}</span>
      <span className="v">{children}</span>
    </>
  );
}
