import type { Attempt } from "./types";

export class ApiError extends Error {
  status: number;
  attempts: Attempt[];
  constructor(status: number, reason: string, attempts: Attempt[] = []) {
    super(reason);
    this.status = status;
    this.attempts = attempts;
  }
}

/** Client-side memo so re-opening a function renders instantly while it revalidates. */
const memo = new Map<string, { t: number; v: unknown }>();
const inflight = new Map<string, Promise<unknown>>();

export function peek<T>(path: string): T | undefined {
  return memo.get(path)?.v as T | undefined;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || "GET").toUpperCase();
  if (method === "GET" && inflight.has(path)) return inflight.get(path) as Promise<T>;
  const p = (async () => {
    let res: Response;
    try {
      res = await fetch(path, {
        ...init,
        headers: { "Content-Type": "application/json", "X-Atlas-Client": "1", ...(init?.headers || {}) },
      });
    } catch {
      throw new ApiError(0, "Backend unreachable — is the server running?");
    }
    let body: any = null;
    const text = await res.text();
    try {
      body = text ? JSON.parse(text) : null;
    } catch {
      body = null;
    }
    // The backend reports data-unavailable as 200 + {error, status} for this client (keeps the console clean)
    if (res.ok && body && body.error && typeof body.status === "number" && body.status >= 400) {
      throw new ApiError(body.status, body.error.reason || "unavailable", body.error.attempts || []);
    }
    if (!res.ok) {
      const e = body?.error || {};
      const detail = typeof body?.detail === "string" ? body.detail : Array.isArray(body?.detail) ? body.detail.map((d: any) => d.msg).join("; ") : "";
      throw new ApiError(res.status, e.reason || detail || `HTTP ${res.status}`, e.attempts || []);
    }
    if (method === "GET") memo.set(path, { t: Date.now(), v: body });
    return body as T;
  })();
  if (method === "GET") {
    inflight.set(path, p);
    p.finally(() => inflight.delete(path)).catch(() => {});
  }
  return p;
}

export const post = <T,>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const del = <T,>(path: string) => api<T>(path, { method: "DELETE" });

export function invalidate(prefix: string) {
  for (const k of memo.keys()) if (k.startsWith(prefix)) memo.delete(k);
}
