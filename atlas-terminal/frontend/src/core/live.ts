/** Single WebSocket to the backend quote hub, ref-counted subscriptions, auto-reconnect. */
import type { Meta, QuoteEntry } from "./types";

type Listener = (sym: string, q: QuoteEntry) => void;

class LiveClient {
  ws: WebSocket | null = null;
  refs = new Map<string, number>();
  listeners = new Set<Listener>();
  latest = new Map<string, QuoteEntry>();
  status: "connecting" | "open" | "closed" = "closed";
  statusListeners = new Set<(s: string) => void>();
  private retry = 1000;

  connect() {
    if (this.ws && this.ws.readyState <= 1) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.setStatus("connecting");
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 1000;
      this.setStatus("open");
      this.sendSet();
    };
    ws.onclose = () => {
      this.setStatus("closed");
      setTimeout(() => this.connect(), this.retry);
      this.retry = Math.min(this.retry * 2, 15000);
    };
    ws.onerror = () => ws.close();
    ws.onmessage = (ev) => {
      let msg: any;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (msg.type === "quotes") {
        for (const [sym, q] of Object.entries(msg.quotes as Record<string, QuoteEntry>)) this.emit(sym, q);
      } else if (msg.type === "trade") {
        const prev = this.latest.get(msg.symbol);
        if (!prev?.data) return;
        const pc = prev.data.prev_close;
        const last = msg.price as number;
        const change = typeof pc === "number" ? last - pc : prev.data.change;
        const change_pct = typeof pc === "number" && pc ? ((last - pc) / pc) * 100 : prev.data.change_pct;
        this.emit(msg.symbol, { ...prev, data: { ...prev.data, last, change, change_pct }, meta: msg.meta as Meta });
      } else if (msg.type === "alert") {
        window.dispatchEvent(new CustomEvent("atlas-alert", { detail: msg }));
      } else if (msg.type === "paper_fill") {
        window.dispatchEvent(new CustomEvent("atlas-paper", { detail: msg.fill }));
      }
    };
  }

  private setStatus(s: LiveClient["status"]) {
    this.status = s;
    this.statusListeners.forEach((f) => f(s));
  }

  private emit(sym: string, q: QuoteEntry) {
    const prev = this.latest.get(sym);
    if (q.error && prev?.data) return; // keep last good value
    const merged = prev?.ext && !q.ext ? { ...q, ext: prev.ext } : q;
    this.latest.set(sym, merged);
    this.listeners.forEach((l) => l(sym, merged));
  }

  private sendSet() {
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ op: "set", symbols: [...this.refs.keys()] }));
  }

  subscribe(symbols: string[]) {
    let changed = false;
    for (const s of symbols) {
      const n = this.refs.get(s) || 0;
      this.refs.set(s, n + 1);
      if (!n) changed = true;
    }
    if (changed) this.sendSet();
    this.connect();
    return () => {
      let removed = false;
      for (const s of symbols) {
        const n = (this.refs.get(s) || 1) - 1;
        if (n <= 0) {
          this.refs.delete(s);
          removed = true;
        } else this.refs.set(s, n);
      }
      if (removed) this.sendSet();
    };
  }

  seed(sym: string, q: QuoteEntry) {
    if (!this.latest.get(sym)?.data && q.data) this.latest.set(sym, q);
  }
}

export const live = new LiveClient();
