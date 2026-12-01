import { FN_BY_CODE } from "./functions";

export interface ParsedCommand {
  ticker?: string;
  fn?: string;
  args: string[];
}

const SYMBOL_RE = /^[A-Z0-9^=.\-/]{1,20}$/;

/**
 * `TICKER FUNCTION [args]`, `FUNCTION [args]`, or `TICKER` alone.
 * Also accepts `FUNCTION TICKER` (e.g. "DES AAPL") for convenience when the
 * second token is not a function and the function needs a ticker.
 */
export function parseCommand(input: string): ParsedCommand | null {
  const tokens = input.trim().toUpperCase().split(/\s+/).filter(Boolean);
  if (!tokens.length) return null;
  const [a, b, ...rest] = tokens;
  if (FN_BY_CODE.has(a)) {
    const def = FN_BY_CODE.get(a)!;
    if (b && (def.needsTicker || def.acceptsTicker) && !FN_BY_CODE.has(b) && SYMBOL_RE.test(b) && !isSpan(b)) {
      return { fn: a, ticker: b, args: rest };
    }
    return { fn: a, args: tokens.slice(1) };
  }
  if (!SYMBOL_RE.test(a)) return null;
  if (b && FN_BY_CODE.has(b)) return { ticker: a, fn: b, args: rest };
  if (b) return null;
  return { ticker: a, args: [] };
}

const SPANS = new Set(["1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "MAX"]);
export function isSpan(s: string) {
  return SPANS.has(s);
}
