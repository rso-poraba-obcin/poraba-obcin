import type { Municipality } from "./api";
import { valueOf, type Indicator } from "./indicators";

/** Colours of the map from low to high. Lightness falls all the way while the hue runs through
 *  yellow, red, violet and blue, which gives many distinguishable steps: a doubling is about
 *  12 units apart in OKLab (viridis: 8), also with red-green colour blindness at least 7. */
const RAMP = [
  "#fff8b8",
  "#ffd84a",
  "#ffa32b",
  "#f9653a",
  "#dd2f5b",
  "#a81b86",
  "#6a23a8",
  "#3330a0",
  "#14246a",
  "#060b2a",
].map((hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)));

/** Colour at position t (0..1) of the ramp. */
export function rampColour(t: number): string {
  const at = Math.min(1, Math.max(0, t)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(at));
  const mix = RAMP[i].map((c, k) => Math.round(c + (RAMP[i + 1][k] - c) * (at - i)));
  return `rgb(${mix.join(", ")})`;
}

/** In dark mode the ramp runs the other way (high values are the bright ones) and leaves out
 *  its darkest part, which would vanish in the background. */
export const areaColour = (t: number) =>
  `light-dark(${rampColour(t)}, ${rampColour((1 - t) * 0.88)})`;

export interface LogScale {
  /** 0 for the smallest value, 1 for the largest. */
  position: (value: number) => number;
  ticks: number[];
}

/** Logarithmic scale over all values: doubling moves the colour by the same amount everywhere,
 *  so 15 -> 30 million is as visible as 1 -> 2 million. Values <= 0 sit at the low end. */
export function logScale(values: number[]): LogScale {
  const positive = values.filter((v) => v > 0);
  if (!positive.length) return { position: () => 0, ticks: [] };
  const min = Math.min(...positive);
  const max = Math.max(...positive);
  const span = Math.log(max / min);
  const ticks: number[] = [];
  for (let e = Math.floor(Math.log10(min)); e <= Math.log10(max); e++)
    for (const m of [1, 2, 5]) {
      const v = Number(`${m}e${e}`);
      if (v >= min && v <= max) ticks.push(v);
    }
  return {
    position: (v) => (v > 0 && span > 0 ? Math.min(1, Math.max(0, Math.log(v / min) / span)) : 0),
    ticks,
  };
}

/** The ticks that fit on the legend: 1, 10, 100 ... first, then 5s, then 2s. */
export function spacedTicks({ ticks, position }: LogScale, gap = 0.135): number[] {
  const kept: number[] = [];
  for (const digit of ["1", "5", "2"])
    for (const t of ticks)
      if (
        t.toExponential()[0] === digit &&
        kept.every((k) => Math.abs(position(k) - position(t)) >= gap)
      )
        kept.push(t);
  return kept.sort((a, b) => a - b);
}

export interface MapColours {
  scale: LogScale;
  /** Colour by municipality code; those without data are left out. */
  colours: Map<string, string>;
  missing: number;
}

export function mapColours(items: Municipality[], indicator: Indicator): MapColours {
  const values = items.flatMap((m) => {
    const value = valueOf(m, indicator);
    return value === null ? [] : [{ sifra: m.sifra, value }];
  });
  const scale = logScale(values.map((v) => v.value));
  return {
    scale,
    colours: new Map(values.map((v) => [v.sifra, areaColour(scale.position(v.value))])),
    missing: items.length - values.length,
  };
}

/** Axis ticks from 0 at round steps (1, 2, 2.5, 5 x 10^n); the last one is >= max. */
export function niceTicks(max: number, target = 4): number[] {
  if (max <= 0) return [0];
  const raw = max / target;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * pow >= raw) ?? 10) * pow;
  const n = Math.ceil(max / step - 1e-9);
  return Array.from({ length: n + 1 }, (_, i) => i * step);
}
