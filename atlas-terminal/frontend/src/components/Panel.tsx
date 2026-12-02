import { useEffect, useRef, useState } from "react";
import { FN_BY_CODE } from "../core/functions";
import { symbolName } from "../core/hooks";
import { useStore } from "../core/store";
import { renderFunction } from "../functions";
import { CommandLine, type CommandLineHandle } from "./CommandLine";

export const panelInputs: (CommandLineHandle | null)[] = [];

export function Panel({ index }: { index: number }) {
  const p = useStore((s) => s.panels[index]);
  const focused = useStore((s) => s.focused === index);
  const focus = useStore((s) => s.focus);
  const cycleLink = useStore((s) => s.cycleLink);
  const [err, setErr] = useState<string | null>(null);
  const cl = useRef<CommandLineHandle>(null);

  useEffect(() => {
    panelInputs[index] = cl.current;
  });
  useEffect(() => setErr(null), [p.ticker, p.fn]);

  const def = FN_BY_CODE.get(p.fn);
  const name = symbolName(p.ticker);
  const showTicker = def?.needsTicker || (p.ticker && ["NEWS", "ALRT", "INST", "INSD", "ETF", "BACKTEST"].includes(p.fn));

  return (
    <div className={`panel ${focused ? "focused" : ""}`} onMouseDown={() => !focused && focus(index)}>
      <div className="panel-head">
        <div className="panel-num" data-tip={`Panel ${index + 1} — Ctrl/Alt+${index + 1} to focus`} onClick={() => cl.current?.focus()}>
          {index + 1}
        </div>
        <button
          className={`link-chip ${p.link || ""}`}
          data-tip={`Link group: ${p.link ? { R: "red", G: "green", B: "blue", Y: "yellow" }[p.link] : "none"} (click to cycle).\nLinked panels share their ticker.`}
          onClick={() => cycleLink(index)}
        />
        <CommandLine ref={cl} panel={index} onError={setErr} placeholder={focused ? "TICKER FUNCTION ⏎  (/ to focus, Esc back)" : ""} />
        <div className="panel-title" data-tip={def ? `${def.code} — ${def.desc}` : ""}>
          <span className="fn">{p.fn}</span>
          {showTicker && <span className="label">{p.ticker}</span>}
          {showTicker && name && <span className="muted"> {name}</span>}
          {!showTicker && <span className="muted">{def?.name}</span>}
        </div>
      </div>
      {err && (
        <div className="err" style={{ padding: "2px 8px", borderBottom: "1px solid var(--line)" }}>
          {err}
        </div>
      )}
      <div className="panel-body">{renderFunction(p, index)}</div>
    </div>
  );
}
