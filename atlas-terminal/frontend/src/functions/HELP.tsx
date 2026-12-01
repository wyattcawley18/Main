import { useMemo, useState } from "react";
import { FUNCTIONS, type Category } from "../core/functions";
import { score } from "../core/fuzzy";
import { useStore } from "../core/store";

const SHORTCUTS: [string, string][] = [
  ["TICKER FUNCTION ⏎", "Run a function, e.g. AAPL DES, MSFT CH 5Y"],
  ["FUNCTION ⏎", "Run on the panel's current ticker (or a market-wide function)"],
  ["TICKER ⏎", "Change ticker, keeping the panel's function"],
  ["Tab", "Accept autocomplete suggestion"],
  ["↑ / ↓", "Command history (or move through suggestions)"],
  ["Esc", "Close suggestions → clear input → go back"],
  ["/", "Focus the command line of the active panel"],
  ["Ctrl+1…6 / Alt+1…6", "Focus panel 1–6 (Alt works where the browser reserves Ctrl+digit)"],
  ["Ctrl+K", "Command palette (functions, tickers, layouts, links, decimals)"],
  ["F1", "This help"],
  ["Link chip (■)", "Click to cycle link color; panels with the same color share a ticker"],
  ["Hover any number", "Shows source, data timestamp and REAL-TIME / DELAYED / END-OF-DAY"],
];

export function HelpDirectory({ autoFocus, onRun }: { autoFocus?: boolean; onRun?: () => void }) {
  const [q, setQ] = useState("");
  const run = useStore((s) => s.run);
  const focused = useStore((s) => s.focused);
  const list = useMemo(() => {
    const t = q.trim();
    if (!t) return FUNCTIONS;
    return FUNCTIONS.map((f) => ({ f, sc: Math.max(score(t, f.code) + 100, score(t, f.name), score(t, f.desc) * 0.5) }))
      .filter((x) => x.sc > 0)
      .sort((a, b) => b.sc - a.sc)
      .map((x) => x.f);
  }, [q]);
  const cats: Category[] = ["EQUITY", "MARKETS", "TOOLS"];
  return (
    <div className="pad">
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 6 }}>
        <span className="label">FUNCTION DIRECTORY</span>
        <input className="inp" style={{ flex: 1 }} autoFocus={autoFocus} placeholder="Search functions…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {cats.map((c) => {
        const fns = list.filter((f) => f.category === c);
        if (!fns.length) return null;
        return (
          <div key={c}>
            <div className="section-h">{c}</div>
            {fns.map((f) => (
              <div
                key={f.code}
                style={{ display: "grid", gridTemplateColumns: "64px 150px 1fr 190px", gap: 8, padding: "1px 4px", cursor: "pointer" }}
                className="suggest-row"
                onClick={() => {
                  run(focused, f.example);
                  onRun?.();
                }}
                data-tip={`Click to run: ${f.example}${f.args ? `\nArgs: ${f.args}` : ""}`}
              >
                <span className="k">{f.code}</span>
                <span className="label">{f.name}</span>
                <span className="d" style={{ whiteSpace: "normal" }}>{f.desc}</span>
                <span className="muted">{f.example}</span>
              </div>
            ))}
          </div>
        );
      })}
      <div className="section-h">KEYBOARD</div>
      {SHORTCUTS.map(([k, d]) => (
        <div key={k} style={{ display: "grid", gridTemplateColumns: "220px 1fr", gap: 8, padding: "1px 4px" }}>
          <span className="kbd" style={{ justifySelf: "start" }}>{k}</span>
          <span className="label">{d}</span>
        </div>
      ))}
    </div>
  );
}

export default function HELP() {
  return <HelpDirectory />;
}
