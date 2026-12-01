import { useApi } from "../core/hooks";
import { fmt, fmtTime, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import { Fresh } from "../components/Val";
import type { FnProps } from ".";

interface Coin {
  id: string;
  symbol: string;
  name: string;
  current_price: number | null;
  market_cap: number | null;
  market_cap_rank?: number | null;
  total_volume: number | null;
  high_24h?: number | null;
  low_24h?: number | null;
  price_change_percentage_1h_in_currency?: number | null;
  price_change_percentage_24h_in_currency?: number | null;
  price_change_percentage_7d_in_currency?: number | null;
  circulating_supply?: number | null;
  last_updated: string | null;
}

function priceDec(v: number | null) {
  if (v == null) return 2;
  return v >= 100 ? 2 : v >= 1 ? 4 : 6;
}

export default function CRYPTO(_: FnProps) {
  const { data, error, loading } = useApi<{ data: Coin[]; meta: Meta }>("/api/crypto", 60000);
  if (loading && !data) return <Loading what="crypto markets" />;
  if (error && !data) return <ErrorBox error={error} what="crypto markets" />;
  if (!data) return null;
  const m = data.meta;
  const tip = (c: Coin) => `${metaTip(m)}\nCoin updated: ${fmtTime(c.last_updated, true)}`;
  const cols: Col<Coin>[] = [
    { key: "market_cap_rank", label: "#", kind: "int", width: 40 },
    { key: "name", label: "Coin", kind: "text", width: 150, render: (c) => <span className="label">{c.name}</span> },
    { key: "symbol", label: "Sym", kind: "text", width: 60, get: (c) => c.symbol?.toUpperCase() },
    { key: "current_price", label: "Price $", kind: "price", width: 110, tip, render: (c) => <span data-tip={tip(c)}>{fmt(c.current_price, priceDec(c.current_price))}</span> },
    { key: "price_change_percentage_1h_in_currency", label: "1h %", kind: "pct", width: 70, color: true, tip },
    { key: "price_change_percentage_24h_in_currency", label: "24h %", kind: "pct", width: 70, color: true, tip },
    { key: "price_change_percentage_7d_in_currency", label: "7d %", kind: "pct", width: 70, color: true, tip },
    { key: "market_cap", label: "Mkt Cap", kind: "big", width: 95, tip },
    { key: "total_volume", label: "24h Vol", kind: "big", width: 95, tip },
    { key: "high_24h", label: "24h High", kind: "price", width: 100, render: (c) => <span>{fmt(c.high_24h, priceDec(c.high_24h ?? null))}</span> },
    { key: "low_24h", label: "24h Low", kind: "price", width: 100, render: (c) => <span>{fmt(c.low_24h, priceDec(c.low_24h ?? null))}</span> },
    { key: "circulating_supply", label: "Circ Supply", kind: "big", width: 95 },
  ];
  return (
    <DataTable
      rows={data.data}
      cols={cols}
      rowKey={(c) => c.id}
      filename="crypto"
      toolbar={
        <div className="toolbar">
          <span className="label">TOP COINS BY MARKET CAP (USD)</span>
          <span style={{ marginLeft: "auto" }} />
          <span className="muted" data-tip={metaTip(m)}>
            {m.source} {m.note ? `· ${m.note}` : ""} <Fresh meta={m} />
          </span>
        </div>
      }
    />
  );
}
