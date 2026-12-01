import { useMemo, useState } from "react";
import { useApi } from "../core/hooks";
import { fmtInt, metaTip } from "../core/format";
import type { Meta } from "../core/types";
import { DataTable, type Col } from "../components/DataTable";
import { ErrorBox, Loading } from "../components/Status";
import type { FnProps } from ".";

interface Filing {
  accession: string;
  filed: string;
  period: string | null;
  form: string;
  description: string | null;
  items: string | null;
  size: number | null;
  url: string;
  index_url: string;
}
interface Resp {
  name: string;
  cik: number;
  filings: Filing[];
  forms: string[];
  meta: Meta;
}

const QUICK = ["ALL", "10-K", "10-Q", "8-K", "4", "DEF 14A", "S-1", "13F-HR", "SC 13G", "6-K", "20-F"];

export default function FIL({ ticker, args }: FnProps) {
  const { data, error, loading } = useApi<Resp>(ticker ? `/api/filings/${encodeURIComponent(ticker)}` : null);
  const [form, setForm] = useState<string>(args[0] && QUICK.includes(args[0]) ? args[0] : "ALL");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Filing | null>(null);

  const rows = useMemo(() => {
    let r = data?.filings || [];
    if (form !== "ALL") r = r.filter((f) => f.form === form || f.form === `${form}/A`);
    if (q.trim()) {
      const t = q.toLowerCase();
      r = r.filter((f) => `${f.form} ${f.description || ""} ${f.items || ""} ${f.filed}`.toLowerCase().includes(t));
    }
    return r;
  }, [data, form, q]);

  if (!ticker) return null;
  if (loading && !data) return <Loading what={`${ticker} filings`} />;
  if (error && !data) return <ErrorBox error={error} what={`${ticker} SEC filings`} />;
  if (!data) return null;

  if (open) {
    return (
      <div
        style={{ display: "flex", flexDirection: "column", height: "100%" }}
        tabIndex={-1}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            setOpen(null);
          }
        }}
      >
        <div className="toolbar">
          <button className="btn sm" onClick={() => setOpen(null)} data-tip="Back to the filing list (Esc)">
            ◀ LIST
          </button>
          <span className="label">
            {open.form} · filed {open.filed}
            {open.period ? ` · period ${open.period}` : ""}
          </span>
          <span className="muted">{open.description}</span>
          <span style={{ marginLeft: "auto" }} />
          <a href={open.index_url} target="_blank" rel="noreferrer">Filing index ↗</a>
          <a href={open.url} target="_blank" rel="noreferrer">Open on SEC.gov ↗</a>
        </div>
        <iframe
          title={`${open.form} ${open.accession}`}
          src={`/api/filing-doc?url=${encodeURIComponent(open.url)}`}
          sandbox="allow-popups allow-popups-to-escape-sandbox"
          style={{ flex: 1, border: 0, background: "#fff", width: "100%" }}
        />
      </div>
    );
  }

  const cols: Col<Filing>[] = [
    { key: "filed", label: "Filed", kind: "text", width: 92 },
    { key: "form", label: "Form", kind: "text", width: 80, render: (r) => <span className="label">{r.form}</span> },
    { key: "period", label: "Period", kind: "text", width: 92 },
    { key: "description", label: "Description", kind: "text", width: 330, get: (r) => r.description || (r.items ? `Items ${r.items}` : null) },
    { key: "items", label: "8-K Items", kind: "text", width: 110 },
    { key: "size", label: "Size (KB)", kind: "int", width: 84, get: (r) => (r.size ? r.size / 1024 : null), render: (r) => <span>{r.size ? fmtInt(r.size / 1024) : "N/A"}</span> },
    { key: "accession", label: "Accession", kind: "text", width: 180, render: (r) => <span className="muted">{r.accession}</span> },
  ];

  return (
    <DataTable
      rows={rows}
      cols={cols}
      rowKey={(r) => r.accession}
      filename={`${ticker}-filings`}
      onActivate={setOpen}
      toolbar={
        <div className="toolbar">
          {QUICK.filter((f) => f === "ALL" || data.forms.includes(f)).map((f) => (
            <button key={f} className={`btn sm ${form === f ? "on" : ""}`} onClick={() => setForm(f)}>
              {f}
            </button>
          ))}
          <select className="inp" value={QUICK.includes(form) ? "" : form} onChange={(e) => setForm(e.target.value || "ALL")} data-tip="Every form type this company has filed">
            <option value="">more forms…</option>
            {data.forms.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
          <input className="inp" style={{ width: 140 }} placeholder="filter text" value={q} onChange={(e) => setQ(e.target.value)} />
          <span style={{ marginLeft: "auto" }} />
          <span className="muted" data-tip={metaTip(data.meta)}>
            {data.name} · CIK {data.cik} · {data.meta.source}
          </span>
        </div>
      }
      footer={<span className="muted">Enter/double-click opens the filing in this panel</span>}
    />
  );
}
