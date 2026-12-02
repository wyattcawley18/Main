import { forwardRef, useImperativeHandle, useMemo, useRef, useState } from "react";
import { FUNCTIONS, FN_BY_CODE } from "../core/functions";
import { score, searchSymbols } from "../core/fuzzy";
import { useSymbols } from "../core/hooks";
import { parseCommand } from "../core/commands";
import { useStore } from "../core/store";
import { usePrefs } from "../core/prefs";

export interface Suggestion {
  kind: "fn" | "sym" | "span" | "alias";
  key: string;
  desc: string;
  tail?: string;
}

const SPAN_SUGGEST = ["1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "MAX"];

export function useSuggestions(text: string, limit = 10): { list: Suggestion[]; tokenStart: number } {
  const { rows } = useSymbols();
  const aliases = usePrefs((s) => s.prefs.aliases);
  return useMemo(() => {
    const tokens = text.toUpperCase().split(/\s+/);
    const cur = tokens[tokens.length - 1] || "";
    const tokenStart = text.length - cur.length;
    const prev = tokens.slice(0, -1).filter(Boolean);
    if (!cur) return { list: [], tokenStart };
    const fnMatches = (q: string): Suggestion[] =>
      FUNCTIONS.map((f) => ({ f, sc: Math.max(score(q, f.code) + 200, score(q, f.name) * 0.6) }))
        .filter((x) => x.sc > 0)
        .sort((a, b) => b.sc - a.sc)
        .slice(0, limit)
        .map(({ f }) => ({ kind: "fn", key: f.code, desc: f.name, tail: f.category }));
    const symMatches = (q: string, n = limit): Suggestion[] =>
      searchSymbols(rows, q, n).map((r) => ({ kind: "sym", key: r.s, desc: r.n, tail: r.x }));

    if (prev.length === 0) {
      const al: Suggestion[] = aliases.filter((a) => a.name.startsWith(cur)).map((a) => ({ kind: "alias", key: a.name,
        desc: a.kind === "layout" ? `alias → layout “${a.value}”` : `alias → ${a.value}`, tail: "ALIAS" }));
      if (al.length) return { list: al.slice(0, limit), tokenStart };
      const fns = fnMatches(cur).filter((s) => s.key.startsWith(cur) || cur.length > 2);
      const syms = symMatches(cur);
      const exactFn = fns.filter((s) => s.key === cur);
      const exactSym = syms.filter((s) => s.key === cur);
      const rest = [...fns.filter((s) => s.key !== cur && s.key.startsWith(cur)), ...syms.filter((s) => s.key !== cur), ...fns.filter((s) => !s.key.startsWith(cur))];
      const seen = new Set<string>();
      const list = [...exactSym, ...exactFn, ...rest].filter((s) => {
        const k = s.kind + s.key;
        if (seen.has(k)) return false;
        seen.add(k);
        return true;
      });
      return { list: list.slice(0, limit), tokenStart };
    }
    const first = prev[0];
    if (FN_BY_CODE.has(first)) {
      if (first === "CH" || (prev.length >= 1 && FN_BY_CODE.get(first)?.code === "CH")) {
        const spans = SPAN_SUGGEST.filter((s) => s.startsWith(cur)).map((s) => ({ kind: "span" as const, key: s, desc: "chart span" }));
        return { list: [...spans, ...symMatches(cur, limit - spans.length)], tokenStart };
      }
      return { list: symMatches(cur), tokenStart };
    }
    // ticker already typed: suggest functions, then (for CH args) spans
    if (prev.length === 1) return { list: fnMatches(cur), tokenStart };
    if (prev[1] === "CH") {
      const spans = SPAN_SUGGEST.filter((s) => s.startsWith(cur)).map((s) => ({ kind: "span" as const, key: s, desc: "chart span" }));
      return { list: [...spans, ...symMatches(cur, 6)], tokenStart };
    }
    return { list: symMatches(cur), tokenStart };
  }, [text, rows, limit]);
}

export interface CommandLineHandle {
  focus: () => void;
}

export const CommandLine = forwardRef<CommandLineHandle, { panel: number; placeholder?: string; onError: (msg: string | null) => void }>(function CommandLine({ panel, placeholder, onError }, ref) {
  const run = useStore((s) => s.run);
  const back = useStore((s) => s.back);
  const history = useStore((s) => s.panels[panel].history);
  const focus = useStore((s) => s.focus);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState(-1);
  const [hIdx, setHIdx] = useState<number | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const { list, tokenStart } = useSuggestions(text);

  useImperativeHandle(ref, () => ({ focus: () => inputRef.current?.focus() }));

  const complete = (s: Suggestion) => {
    const next = text.slice(0, tokenStart) + s.key + " ";
    setText(next);
    setSel(-1);
    return next;
  };

  const execute = (cmd: string) => {
    const c = cmd.trim();
    if (!c) return;
    let err: string | null = null;
    if (!parseCommand(c) && list.length) {
      // e.g. typed a company name: take the best suggestion
      err = run(panel, (text.slice(0, tokenStart) + list[0].key).trim());
    } else err = run(panel, c);
    onError(err);
    if (!err) {
      setText("");
      setOpen(false);
      setHIdx(null);
    }
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const showing = open && list.length > 0 && text.trim().length > 0;
    if (e.key === "Enter") {
      e.preventDefault();
      if (showing && sel >= 0) execute(complete(list[sel]));
      else execute(text);
    } else if (e.key === "Tab") {
      if (showing) {
        e.preventDefault();
        complete(list[Math.max(0, sel)]);
      }
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      if (showing) setSel((i) => Math.min(list.length - 1, i + 1));
      else if (hIdx !== null) {
        const n = hIdx + 1;
        if (n >= history.length) {
          setHIdx(null);
          setText("");
        } else {
          setHIdx(n);
          setText(history[n]);
        }
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (showing && sel > 0) setSel((i) => i - 1);
      else if (showing && sel === 0) setSel(-1);
      else if (history.length) {
        const n = hIdx === null ? history.length - 1 : Math.max(0, hIdx - 1);
        setHIdx(n);
        setText(history[n]);
        setOpen(false);
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (showing) setOpen(false);
      else if (text) {
        setText("");
        setHIdx(null);
      } else {
        back(panel);
        onError(null);
      }
    }
  };

  return (
    <div className="cmd-wrap">
      <input
        ref={inputRef}
        className="cmd"
        value={text}
        spellCheck={false}
        autoComplete="off"
        placeholder={placeholder || "TICKER FUNCTION ⏎"}
        onFocus={() => focus(panel)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
          setSel(-1);
          setHIdx(null);
        }}
        onKeyDown={onKeyDown}
      />
      {open && list.length > 0 && text.trim() && (
        <div className="suggest">
          {list.map((s, i) => (
            <div
              key={s.kind + s.key}
              className={`suggest-row ${i === sel ? "sel" : ""}`}
              onMouseDown={(e) => {
                e.preventDefault();
                const next = complete(s);
                if (s.kind === "fn" || s.kind === "alias") execute(next);
                else inputRef.current?.focus();
              }}
            >
              <span className="k">{s.key}</span>
              <span className="d">{s.desc}</span>
              <span className="t">{s.kind === "fn" ? "FUNCTION" : s.tail}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
});
