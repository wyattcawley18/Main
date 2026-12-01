import { useApi } from "../core/hooks";
import type { QuoteEntry } from "../core/types";
import { QuoteGroups } from "../components/QuoteGroups";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Resp {
  groups: Record<string, (QuoteEntry & { symbol: string; name: string; type: string })[]>;
  note: string;
}

export default function CMDTY({ panel }: FnProps) {
  const { data, error, loading } = useApi<Resp>("/api/cmdty", 60000);
  if (loading && !data) return <Loading what="commodities" />;
  if (error && !data) return <ErrorBox error={error} what="commodities" />;
  if (!data) return null;
  const groups = Object.entries(data.groups).map(([title, rows]) => ({
    title,
    rows: rows.map((r) => ({ symbol: r.symbol, name: r.name, tag: r.type, entry: r })),
  }));
  return (
    <>
      <div className="pad muted" style={{ borderBottom: "1px solid var(--line)" }}>
        {data.note}
      </div>
      <QuoteGroups groups={groups} panel={panel} showVolume decimalsFor={(s) => (s === "NG=F" || s === "HG=F" || s === "RB=F" || s === "HO=F" ? 3 : 2)} />
    </>
  );
}
