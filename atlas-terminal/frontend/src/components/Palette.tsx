import { useEffect, useMemo, useRef, useState } from "react";
import { FUNCTIONS } from "../core/functions";
import { score } from "../core/fuzzy";
import { useStore, type LayoutCount } from "../core/store";
import { useSuggestions } from "./CommandLine";
import { api, post, del } from "../core/api";

interface Action {
  key: string;
  desc: string;
  tail: string;
  run: () => void | Promise<void>;
}

export function Palette() {
  const open = useStore((s) => s.palette);
  const setPalette = useStore((s) => s.setPalette);
  const focused = useStore((s) => s.focused);
  const run = useStore((s) => s.run);
  const setCount = useStore((s) => s.setCount);
  const setLink = useStore((s) => s.setLink);
  const setDecimals = useStore((s) => s.setDecimals);
  const decimals = useStore((s) => s.decimals);
  const snapshot = useStore((s) => s.snapshot);
  const restore = useStore((s) => s.restore);
  const setHelp = useStore((s) => s.setHelp);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [layouts, setLayouts] = useState<{ name: string; layout: any }[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const sugg = useSuggestions(q, 8);

  useEffect(() => {
    if (open) {
      setQ("");
      setSel(0);
      setMsg(null);
      setTimeout(() => input.current?.focus(), 0);
      api<{ layouts: { name: string; layout: any }[] }>("/api/layouts").then((r) => setLayouts(r.layouts)).catch(() => {});
    }
  }, [open]);

  const actions: Action[] = useMemo(() => {
    const a: Action[] = [];
    for (const n of [1, 2, 4, 6] as LayoutCount[]) a.push({ key: `LAYOUT ${n}`, desc: `${n}-panel workspace`, tail: "layout", run: () => setCount(n) });
    for (const [c, name] of [["R", "red"], ["G", "green"], ["B", "blue"], ["Y", "yellow"]] as const)
      a.push({ key: `LINK ${name.toUpperCase()}`, desc: `Put panel ${focused + 1} in the ${name} link group`, tail: "link", run: () => setLink(focused, c) });
    a.push({ key: "UNLINK", desc: `Remove panel ${focused + 1} from its link group`, tail: "link", run: () => setLink(focused, null) });
    a.push({ key: "DECIMALS +", desc: `More decimals (now ${decimals})`, tail: "display", run: () => setDecimals(decimals + 1) });
    a.push({ key: "DECIMALS -", desc: `Fewer decimals (now ${decimals})`, tail: "display", run: () => setDecimals(decimals - 1) });
    a.push({
      key: "SAVE LAYOUT",
      desc: "Save the workspace as… (type: SAVE LAYOUT name)",
      tail: "layout",
      run: async () => {
        const name = q.toUpperCase().startsWith("SAVE LAYOUT ") ? q.slice(12).trim() : "";
        if (!name) return setMsg("Type a name: SAVE LAYOUT my-desk");
        await post("/api/layouts", { name, layout: snapshot() });
        setMsg(`Saved layout “${name}”`);
      },
    });
    for (const l of layouts) {
      a.push({ key: `LOAD ${l.name.toUpperCase()}`, desc: `Load saved layout “${l.name}”`, tail: "layout", run: () => restore(l.layout) });
      a.push({ key: `DELETE LAYOUT ${l.name.toUpperCase()}`, desc: `Delete saved layout “${l.name}”`, tail: "layout", run: async () => { await del(`/api/layouts/${encodeURIComponent(l.name)}`); setMsg(`Deleted “${l.name}”`); } });
    }
    a.push({ key: "HELP", desc: "Function directory and shortcuts", tail: "help", run: () => setHelp(true) });
    return a;
  }, [focused, decimals, layouts, q, setCount, setLink, setDecimals, snapshot, restore, setHelp]);

  const list = useMemo(() => {
    const t = q.trim();
    const acts = t
      ? actions.map((a) => ({ a, sc: Math.max(score(t, a.key), score(t, a.desc) * 0.5) })).filter((x) => x.sc > 0).sort((x, y) => y.sc - x.sc).map((x) => x.a)
      : actions.slice(0, 6);
    const fnRuns: Action[] = !t
      ? FUNCTIONS.slice(0, 8).map((f) => ({ key: f.code, desc: `${f.name} — ${f.desc}`, tail: "function", run: () => void run(focused, f.code) }))
      : [];
    const cmdRuns: Action[] = sugg.list.map((s) => ({
      key: (q.slice(0, sugg.tokenStart) + s.key).toUpperCase(),
      desc: s.desc,
      tail: s.kind === "fn" ? "run function" : s.kind === "sym" ? "load ticker" : s.kind === "alias" ? "run alias" : "span",
      run: () => {
        const err = run(focused, q.slice(0, sugg.tokenStart) + s.key);
        if (err) throw new Error(err);
      },
    }));
    return [...cmdRuns, ...fnRuns, ...acts].slice(0, 30);
  }, [q, actions, sugg, run, focused]);

  if (!open) return null;

  const exec = async (a?: Action) => {
    try {
      if (!a) {
        const err = run(focused, q);
        if (err) return setMsg(err);
        return setPalette(false);
      }
      await a.run();
      if (!a.key.startsWith("SAVE") && !a.key.startsWith("DELETE")) setPalette(false);
    } catch (e: any) {
      setMsg(e.message);
    }
  };

  return (
    <div className="overlay" onMouseDown={() => setPalette(false)}>
      <div className="palette" onMouseDown={(e) => e.stopPropagation()}>
        <input
          ref={input}
          value={q}
          placeholder={`Command, ticker, company or action (panel ${focused + 1})`}
          onChange={(e) => {
            setQ(e.target.value);
            setSel(0);
            setMsg(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape") setPalette(false);
            else if (e.key === "ArrowDown") {
              e.preventDefault();
              setSel((i) => Math.min(list.length - 1, i + 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setSel((i) => Math.max(0, i - 1));
            } else if (e.key === "Enter") {
              e.preventDefault();
              exec(list[sel]);
            }
          }}
        />
        {msg && <div className="err" style={{ padding: "3px 10px" }}>{msg}</div>}
        <div className="list">
          {list.map((a, i) => (
            <div key={a.key + i} className={`suggest-row ${i === sel ? "sel" : ""}`} onMouseEnter={() => setSel(i)} onMouseDown={() => exec(a)}>
              <span className="k" style={{ minWidth: 170 }}>{a.key}</span>
              <span className="d">{a.desc}</span>
              <span className="t">{a.tail}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
