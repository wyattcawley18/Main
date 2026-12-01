import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, ApiError, peek } from "./api";
import { live } from "./live";
import type { QuoteEntry } from "./types";
import type { SymbolRow } from "./fuzzy";

export interface ApiState<T> {
  data: T | undefined;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

/** Fetch JSON; shows the last client-cached value immediately, revalidates, optional polling. */
export function useApi<T>(path: string | null, refreshMs?: number): ApiState<T> {
  const [data, setData] = useState<T | undefined>(() => (path ? peek<T>(path) : undefined));
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path && peek(path) === undefined);
  const [nonce, setNonce] = useState(0);
  const cur = useRef(path);

  useEffect(() => {
    cur.current = path;
    if (!path) {
      setData(undefined);
      setLoading(false);
      setError(null);
      return;
    }
    const cached = peek<T>(path);
    setData(cached);
    setLoading(cached === undefined);
    setError(null);
    let alive = true;
    const load = () =>
      api<T>(path)
        .then((d) => {
          if (alive && cur.current === path) {
            setData(d);
            setError(null);
          }
        })
        .catch((e: ApiError) => {
          if (alive && cur.current === path) setError(e);
        })
        .finally(() => alive && cur.current === path && setLoading(false));
    load();
    const t = refreshMs ? setInterval(load, refreshMs) : undefined;
    return () => {
      alive = false;
      if (t) clearInterval(t);
    };
  }, [path, refreshMs, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, error, loading, reload };
}

/** Live quotes for a set of symbols via the shared WebSocket. */
export function useLiveQuotes(symbols: string[]): Record<string, QuoteEntry> {
  const key = symbols.join(",");
  const [map, setMap] = useState<Record<string, QuoteEntry>>(() => {
    const m: Record<string, QuoteEntry> = {};
    for (const s of symbols) {
      const q = live.latest.get(s);
      if (q) m[s] = q;
    }
    return m;
  });
  useEffect(() => {
    const set = new Set(symbols);
    const init: Record<string, QuoteEntry> = {};
    for (const s of symbols) {
      const q = live.latest.get(s);
      if (q) init[s] = q;
    }
    setMap(init);
    let pending: Record<string, QuoteEntry> = {};
    let raf = 0;
    const listener = (sym: string, q: QuoteEntry) => {
      if (!set.has(sym)) return;
      pending[sym] = q;
      if (!raf)
        raf = requestAnimationFrame(() => {
          raf = 0;
          const batch = pending;
          pending = {};
          setMap((m) => ({ ...m, ...batch }));
        });
    };
    live.listeners.add(listener);
    const unsub = symbols.length ? live.subscribe(symbols) : () => {};
    return () => {
      live.listeners.delete(listener);
      if (raf) cancelAnimationFrame(raf);
      unsub();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return map;
}

export function useLiveStatus(): string {
  return useSyncExternalStore(
    (cb) => {
      live.statusListeners.add(cb);
      return () => live.statusListeners.delete(cb);
    },
    () => live.status,
  );
}

// ------------------------------------------------------------ symbol universe (loaded once)
let symbols: SymbolRow[] = [];
let symbolsNote: string | null = null;
let symbolsPromise: Promise<void> | null = null;
const symListeners = new Set<() => void>();

export function loadSymbols() {
  if (!symbolsPromise) {
    symbolsPromise = api<{ rows: [string, string, string][]; note: string | null }>("/api/symbols")
      .then((r) => {
        symbols = r.rows.map(([s, n, x]) => ({ s, n, x }));
        symbolsNote = r.note;
        symListeners.forEach((f) => f());
      })
      .catch(() => {
        symbolsPromise = null;
      });
  }
  return symbolsPromise;
}

export function useSymbols(): { rows: SymbolRow[]; note: string | null } {
  const rows = useSyncExternalStore(
    (cb) => {
      symListeners.add(cb);
      loadSymbols();
      return () => symListeners.delete(cb);
    },
    () => symbols,
  );
  return { rows, note: symbolsNote };
}

export function symbolName(sym: string | null | undefined): string | undefined {
  if (!sym) return undefined;
  return symbols.find((r) => r.s === sym)?.n;
}
