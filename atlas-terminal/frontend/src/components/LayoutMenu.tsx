import { useEffect, useRef, useState } from "react";
import { api, del, post } from "../core/api";
import { useStore } from "../core/store";

/** Save / load / delete named workspace layouts (stored in SQLite). */
export function LayoutMenu() {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<{ name: string; layout: any }[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const snapshot = useStore((s) => s.snapshot);
  const restore = useStore((s) => s.restore);
  const ref = useRef<HTMLDivElement>(null);
  const load = () => api<{ layouts: { name: string; layout: any }[] }>("/api/layouts").then((r) => setList(r.layouts)).catch(() => {});
  useEffect(() => {
    if (!open) return;
    load();
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button className="btn sm" onClick={() => setOpen((o) => !o)} data-tip="Save / load workspace layouts">LAYOUTS ▾</button>
      {open && (
        <div className="suggest" style={{ right: 0, left: "auto", minWidth: 240, padding: 4 }}>
          <div className="suggest-row" onMouseDown={async (e) => {
            e.preventDefault();
            const name = prompt("Save current workspace as");
            if (!name) return;
            try {
              await post("/api/layouts", { name, layout: snapshot() });
              setMsg(`Saved “${name}”`);
              load();
            } catch (err: any) {
              setMsg(err.message);
            }
          }}>
            <span className="k">+ SAVE CURRENT…</span>
          </div>
          {msg && <div className="muted" style={{ padding: "0 6px" }}>{msg}</div>}
          {list.length === 0 && <div className="muted" style={{ padding: "2px 6px" }}>No saved layouts yet</div>}
          {list.map((l) => (
            <div key={l.name} className="suggest-row" style={{ alignItems: "center" }}>
              <span className="d" style={{ flex: 1, cursor: "pointer" }} onMouseDown={(e) => { e.preventDefault(); restore(l.layout); setOpen(false); }} data-tip={`${l.layout.count} panels: ${l.layout.panels.slice(0, l.layout.count).map((p: any) => `${p.ticker ? p.ticker + " " : ""}${p.fn}`).join(", ")}`}>
                {l.name}
              </span>
              <button className="btn sm" onMouseDown={async (e) => { e.preventDefault(); await del(`/api/layouts/${encodeURIComponent(l.name)}`); load(); }}>×</button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
