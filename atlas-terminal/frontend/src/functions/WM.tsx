import { useApi } from "../core/hooks";
import type { QuoteEntry } from "../core/types";
import { QuoteGroups } from "../components/QuoteGroups";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Resp {
  regions: Record<string, (QuoteEntry & { symbol: string; name: string; country: string; market_open: boolean })[]>;
}

export default function WM({ panel }: FnProps) {
  const { data, error, loading } = useApi<Resp>("/api/wm", 60000);
  if (loading && !data) return <Loading what="world markets" />;
  if (error && !data) return <ErrorBox error={error} what="world markets" />;
  if (!data) return null;
  const groups = Object.entries(data.regions).map(([title, rows]) => ({
    title,
    rows: rows.map((r) => ({ symbol: r.symbol, name: `${r.name} · ${r.country}`, open: r.market_open, entry: r })),
  }));
  return (
    <>
      <QuoteGroups groups={groups} panel={panel} />
      <div className="muted pad">● = local exchange regular session open now (holidays outside the US not modelled). Index levels via Yahoo; freshness from each quote's own timestamp.</div>
    </>
  );
}
