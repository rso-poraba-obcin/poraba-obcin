import type { Municipality, Totals } from "./api";
import { count, eur, eurCompact, eurTick, pct, pctRound } from "./format";

export interface Indicator {
  id: string;
  label: string;
  description: string;
  /** null = cannot be computed, because the number of residents is not known. */
  value: (t: Totals, residents: number | null) => number | null;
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
    id: "na-prebivalca",
    label: "Poraba na prebivalca",
    description:
      "Poraba, deljena s številom prebivalcev: tako so primerljive male in velike občine",
    value: (t, residents) => (residents ? t.spending / residents : null),
    format: eur,
    short: eur,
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

/** The value of a municipality; null without data. */
export const valueOf = (m: Municipality, indicator: Pick<Indicator, "value">) =>
  m.totals && indicator.value(m.totals, m.residents);

export const findIndicator = (id: string | null) =>
  INDICATORS.find((i) => i.id === id) ?? INDICATORS[0];
