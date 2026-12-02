import { lazy, Suspense, type ComponentType } from "react";
import type { PanelState } from "../core/store";
import { FN_BY_CODE } from "../core/functions";
import { Loading } from "../components/Status";
import HELPModule from "./HELP";

export interface FnProps {
  panel: number;
  ticker: string | null;
  args: string[];
}

const MODULES: Record<string, () => Promise<{ default: ComponentType<FnProps> }>> = {
  DES: () => import("./DES"),
  Q: () => import("./Q"),
  CH: () => import("./CH"),
  WL: () => import("./WL"),
  FIN: () => import("./FIN"),
  EST: () => import("./EST"),
  CMP: () => import("./CMP"),
  NEWS: () => import("./NEWS"),
  FIL: () => import("./FIL"),
  OWN: () => import("./OWN"),
  DIV: () => import("./DIV"),
  WM: () => import("./WM"),
  MOV: () => import("./MOV"),
  HEAT: () => import("./HEAT"),
  FX: () => import("./FX"),
  CRV: () => import("./CRV"),
  CMDTY: () => import("./CMDTY"),
  CRYPTO: () => import("./CRYPTO"),
  ECO: () => import("./ECO"),
  CAL: () => import("./CAL"),
  SCR: () => import("./SCR"),
  PORT: () => import("./PORT"),
  ALRT: () => import("./ALRT"),
  OPT: () => import("./OPT"),
  CORR: () => import("./CORR"),
  CALC: () => import("./CALC"),
  PAPER: () => import("./PAPER"),
  TICKET: () => import("./TICKET"),
  INST: () => import("./INST"),
  INSD: () => import("./INSD"),
  EARN: () => import("./EARN"),
  ETF: () => import("./ETF"),
  MACRO: () => import("./MACRO"),
  STRAT: () => import("./STRAT"),
  BACKTEST: () => import("./BACKTEST"),
  BRIEF: () => import("./BRIEF"),
  SET: () => import("./SET"),
  HELP: () => Promise.resolve({ default: HELPModule }),
};

const cache = new Map<string, ComponentType<FnProps>>();
function component(code: string): ComponentType<FnProps> | null {
  if (!MODULES[code]) return null;
  if (!cache.has(code)) cache.set(code, lazy(MODULES[code]));
  return cache.get(code)!;
}

export function renderFunction(p: PanelState, index: number) {
  const C = component(p.fn);
  if (!C) {
    const def = FN_BY_CODE.get(p.fn);
    return <div className="empty">{def ? `${def.code} (${def.name}) is not built yet.` : `Unknown function ${p.fn}`}</div>;
  }
  return (
    <Suspense fallback={<Loading />}>
      <C key={`${p.fn}:${p.ticker}`} panel={index} ticker={p.ticker} args={p.args} />
    </Suspense>
  );
}
