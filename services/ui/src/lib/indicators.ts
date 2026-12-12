import type { Totals } from "./api";
import { count, eur, eurCompact, eurTick, pct, pctRound } from "./format";

export interface Indicator {
  id: string;
  label: string;
  description: string;
  value: (t: Totals) => number;
  format: (v: number) => string;
  short: (v: number) => string;
  /** Label on the map legend. */
  tick: (v: number) => string;
}

/** What the map can show. A new indicator only needs an entry here. */
export const INDICATORS: Indicator[] = [
  {
    id: "poraba",
    label: "Poraba",
    description: "Plačila brez plač, davkov in prenosov na lastne račune občine",
    value: (t) => t.spending,
    format: eur,
    short: eurCompact,
    tick: eurTick,
  },
  {
    id: "vsa-placila",
    label: "Vsa plačila",
    description: "Vsota vseh plačil z računov občine, vključno s plačami, davki in prenosi",
    value: (t) => t.gross,
    format: eur,
    short: eurCompact,
    tick: eurTick,
  },
  {
    id: "stevilo",
    label: "Število plačil",
    description: "Število posameznih plačil vseh vrst",
    value: (t) => t.payments,
    format: count,
    short: count,
    tick: count,
  },
  {
    id: "delez-plac",
    label: "Delež plač",
    description: "Izplačane plače kot delež vseh plačil občine",
    value: (t) => (t.gross ? t.salary / t.gross : 0),
    format: pct,
    short: pct,
    tick: pctRound,
  },
];

export const findIndicator = (id: string | null) =>
  INDICATORS.find((i) => i.id === id) ?? INDICATORS[0];
