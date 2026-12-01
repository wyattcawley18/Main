/** Small, fast fuzzy scorer: exact > prefix > word-prefix > subsequence. Higher is better; -1 = no match. */
export function score(query: string, text: string): number {
  if (!query) return 0;
  const q = query.toLowerCase();
  const t = text.toLowerCase();
  if (t === q) return 1000;
  if (t.startsWith(q)) return 800 - Math.min(t.length - q.length, 200);
  const wi = t.indexOf(" " + q);
  if (wi >= 0) return 600 - Math.min(wi, 200);
  const idx = t.indexOf(q);
  if (idx >= 0) return 400 - Math.min(idx, 200);
  // subsequence
  let ti = 0;
  let gaps = 0;
  for (let qi = 0; qi < q.length; qi++) {
    const found = t.indexOf(q[qi], ti);
    if (found < 0) return -1;
    gaps += found - ti;
    ti = found + 1;
  }
  return Math.max(1, 200 - gaps * 4);
}

export interface SymbolRow {
  s: string;
  n: string;
  x: string;
}

export function searchSymbols(rows: SymbolRow[], query: string, limit = 12): SymbolRow[] {
  const q = query.trim();
  if (!q) return [];
  const out: { r: SymbolRow; sc: number }[] = [];
  for (const r of rows) {
    const s1 = score(q, r.s);
    const s2 = q.length >= 2 ? score(q, r.n) * 0.9 : -1;
    const sc = Math.max(s1 >= 0 ? s1 + 100 : -1, s2);
    if (sc > 0) out.push({ r, sc: sc - (r.x === "OTC" ? 50 : 0) });
  }
  out.sort((a, b) => b.sc - a.sc || a.r.s.length - b.r.s.length);
  return out.slice(0, limit).map((o) => o.r);
}
