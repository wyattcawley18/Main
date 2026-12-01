import { useState } from "react";
import { useApi } from "../core/hooks";
import { cls, fmt, fmtBig, fmtInt, fmtPct, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Ins {
  name: string;
  share: number | null;
  change: number | null;
  filingDate: string;
  transactionDate: string;
  transactionCode: string;
  code_desc: string;
  transactionPrice: number | null;
  value: number | null;
}
interface Summary {
  months: number;
  buy_count: number;
  sell_count: number;
  buy_shares: number;
  sell_shares: number;
  net_shares: number;
  buy_value: number;
  sell_value: number;
  net_value: number;
  insiders_buying: number;
  insiders_selling: number;
}
interface Holder {
  Holder: string;
  Shares: number;
  pctHeld: number | null;
  Value: number | null;
  pctChange: number | null;
  "Date Reported": string;
}
interface Resp {
  insiders: { rows: Ins[]; meta: Meta; summary: Summary[] } | { error: { reason: string } };
  holders: { data: { institutions: Holder[]; funds: Holder[]; summary: Record<string, number> }; meta: Meta } | { error: { reason: string } };
}

export default function OWN({ ticker }: FnProps) {
  const { data, error, loading } = useApi<Resp>(ticker ? `/api/own/${encodeURIComponent(ticker)}` : null);
  const [tab, setTab] = useState<"insiders" | "inst" | "funds">("inst");
  const [onlyMarket, setOnlyMarket] = useState(false);
  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} ownership`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} ownership`} />;
  if (!data) return null;

  const ins = "rows" in data.insiders ? data.insiders : null;
  const hold = "data" in data.holders ? data.holders : null;

  const summaryBar = (
    <div className="pad" style={{ display: "flex", gap: 18, flexWrap: "wrap", borderBottom: "1px solid var(--line)" }}>
      {ins ? (
        ins.summary.map((s) => (
          <div key={s.months} data-tip={`Open-market purchases (code P) vs sales (code S), last ${s.months} months\n${s.buy_count} buys by ${s.insiders_buying} insiders · ${s.sell_count} sales by ${s.insiders_selling} insiders\n${metaTip(ins.meta)}`}>
            <div className="muted">INSIDER NET {s.months}M</div>
            {s.buy_count + s.sell_count === 0 ? (
              <div className="muted" style={{ fontWeight: 700 }}>NO OPEN-MARKET TRADES</div>
            ) : (
              <div className={cls(s.net_value)} style={{ fontWeight: 700 }}>
                {s.net_value >= 0 ? "NET BUY " : "NET SELL "}${fmtBig(Math.abs(s.net_value))}
              </div>
            )}
            <div className="muted">
              {fmtInt(s.buy_shares)} bought / {fmtInt(s.sell_shares)} sold
            </div>
          </div>
        ))
      ) : (
        <div className="na" data-tip={"error" in data.insiders ? data.insiders.error.reason : ""}>Insiders N/A — {"error" in data.insiders && data.insiders.error.reason}</div>
      )}
      {hold && (
        <div data-tip={metaTip(hold.meta)}>
          <div className="muted">INSTITUTIONAL (13F)</div>
          <div className="label">
            {hold.data.summary.institutionsPercentHeld != null ? fmtPct(hold.data.summary.institutionsPercentHeld * 100, 1, false) : "N/A"} held ·{" "}
            {hold.data.summary.institutionsCount != null ? fmtInt(hold.data.summary.institutionsCount) : "N/A"} holders
          </div>
          <div className="muted">insiders hold {hold.data.summary.insidersPercentHeld != null ? fmtPct(hold.data.summary.insidersPercentHeld * 100, 2, false) : "N/A"}</div>
        </div>
      )}
    </div>
  );

  const tabs = (
    <div className="toolbar">
      <button className={`btn sm ${tab === "inst" ? "on" : ""}`} onClick={() => setTab("inst")}>TOP INSTITUTIONS</button>
      <button className={`btn sm ${tab === "funds" ? "on" : ""}`} onClick={() => setTab("funds")}>TOP FUNDS</button>
      <button className={`btn sm ${tab === "insiders" ? "on" : ""}`} onClick={() => setTab("insiders")}>INSIDER TRANSACTIONS</button>
      {tab === "insiders" && (
        <label style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
          <input type="checkbox" checked={onlyMarket} onChange={(e) => setOnlyMarket(e.target.checked)} /> open-market only (P/S)
        </label>
      )}
      <span style={{ marginLeft: "auto" }} />
      <span className="muted">
        {tab === "insiders" ? (ins ? `${ins.meta.source} · Forms 3/4/5` : "") : hold ? `${hold.meta.source} · as of ${hold.meta.as_of?.slice(0, 10) ?? "N/A"}` : ""}
      </span>
    </div>
  );

  if (tab === "insiders") {
    const rows = ins ? (onlyMarket ? ins.rows.filter((r) => r.transactionCode === "P" || r.transactionCode === "S") : ins.rows) : [];
    const cols: Col<Ins>[] = [
      { key: "transactionDate", label: "Trade date", kind: "text", width: 92 },
      { key: "name", label: "Insider", kind: "text", width: 190 },
      { key: "code_desc", label: "Type", kind: "text", width: 140, render: (r) => <span className={r.transactionCode === "P" ? "up" : r.transactionCode === "S" ? "down" : "muted"} data-tip={`SEC transaction code ${r.transactionCode}`}>{r.code_desc}</span> },
      { key: "change", label: "Shares", kind: "int", width: 100, color: true },
      { key: "transactionPrice", label: "Price", kind: "price", width: 80, render: (r) => <span>{r.transactionPrice ? fmt(r.transactionPrice) : <span className="na" data-tip="No price on the filing (grants, gifts, withholding)">N/A</span>}</span> },
      { key: "value", label: "Value", kind: "big", width: 90 },
      { key: "share", label: "Held after", kind: "int", width: 110 },
      { key: "filingDate", label: "Filed", kind: "text", width: 92 },
    ];
    return (
      <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
        {summaryBar}
        <div style={{ flex: 1, minHeight: 0 }}>
          <DataTable rows={rows} cols={cols} rowKey={(r, i) => `${r.name}-${r.transactionDate}-${i}`} filename={`${ticker}-insiders`} toolbar={tabs} emptyText={ins ? "No insider transactions reported" : "Insider data unavailable"} />
        </div>
      </div>
    );
  }
  const list = hold ? (tab === "inst" ? hold.data.institutions : hold.data.funds) : [];
  const hcols: Col<Holder>[] = [
    { key: "Holder", label: "Holder", kind: "text", width: 280 },
    { key: "Shares", label: "Shares", kind: "int", width: 120 },
    { key: "pctHeld", label: "% Out", kind: "pct", width: 80, get: (r) => (r.pctHeld == null ? null : r.pctHeld * 100), render: (r) => <span>{r.pctHeld == null ? "N/A" : fmtPct(r.pctHeld * 100, 2, false)}</span> },
    { key: "Value", label: "Value", kind: "big", width: 100 },
    { key: "pctChange", label: "Chg in position", kind: "pct", width: 110, get: (r) => (r.pctChange == null ? null : r.pctChange * 100), render: (r) => (r.pctChange == null ? <span className="na">N/A</span> : <span className={cls(r.pctChange)}>{fmtPct(r.pctChange * 100)}</span>) },
    { key: "Date Reported", label: "13F date", kind: "text", width: 96 },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      {summaryBar}
      <div style={{ flex: 1, minHeight: 0 }}>
        <DataTable
          rows={list}
          cols={hcols}
          rowKey={(r) => r.Holder}
          filename={`${ticker}-${tab}`}
          toolbar={tabs}
          emptyText={hold ? "No holders reported" : `Institutional holders N/A — ${"error" in data.holders ? data.holders.error.reason : ""}`}
          footer={<span className="muted">Top 10 as published by Yahoo from 13F filings (free plans don't include full 13F)</span>}
        />
      </div>
    </div>
  );
}
