export type Freshness = "REAL-TIME" | "DELAYED" | "END-OF-DAY";

export interface Meta {
  source: string;
  fetched_at: string;
  freshness: Freshness;
  as_of?: string;
  delay_min?: number;
  cached?: boolean;
  stale?: boolean;
  note?: string;
}

export interface Sourced<T> {
  data: T;
  meta: Meta;
}

/** A single attributed value from the backend (field_value). */
export interface Field<T = unknown> {
  v: T | null;
  na?: string;
  src?: string;
  t?: string;
  fr?: Freshness;
  dm?: number;
  note?: string | null;
}

export interface Attempt {
  provider: string;
  kind: string;
  reason: string;
}

export interface Quote {
  symbol: string;
  name?: string;
  last: number | null;
  change: number | null;
  change_pct: number | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  prev_close?: number | null;
  volume?: number | null;
  bid?: number | null;
  ask?: number | null;
  high_52w?: number | null;
  low_52w?: number | null;
  market_cap?: number | null;
  [k: string]: unknown;
}

export interface QuoteEntry {
  data?: Quote;
  meta?: Meta;
  error?: { reason: string; attempts: Attempt[]; status: number };
  ext?: Sourced<Quote>;
}

export interface Bar {
  t: number;
  /** trading date (exchange timezone) for daily bars */
  d?: string;
  o: number | null;
  h: number | null;
  l: number | null;
  c: number;
  v: number | null;
}
