/** Dots of the recipient map. */
import type { Place } from "./api";
import { contains, type MapGeometry, type Shape } from "./geo";

export interface Dot {
  place: Place;
  x: number;
  y: number;
  /** For a map 1000 units wide; the area is proportional to the amount. */
  r: number;
}

const LARGEST = 30;
const SMALLEST = 2.5; // still visible

export const radius = (amount: number, largest: number) =>
  largest > 0 ? Math.max(SMALLEST, LARGEST * Math.sqrt(Math.max(0, amount) / largest)) : SMALLEST;

/** Largest first, so small dots are drawn on top of large ones. */
export function toDots(places: Place[], map: MapGeometry): Dot[] {
  const largest = Math.max(0, ...places.map((p) => p.amount));
  return [...places]
    .sort((a, b) => b.amount - a.amount)
    .map((place) => {
      const [x, y] = map.project([place.longitude, place.latitude]);
      return { place, x, y, r: radius(place.amount, largest) };
    });
}

/** Share of the money on the map that goes to addresses inside the municipality. */
export function shareAtHome(dots: Dot[], home: Shape): number {
  const sum = (d: Dot[]) => d.reduce((s, { place }) => s + place.amount, 0);
  const all = sum(dots);
  return all ? sum(dots.filter((d) => contains(home, [d.x, d.y]))) / all : 0;
}

/** Round amounts for the legend: the largest of 1, 2, 5 × 10ⁿ that fits, and a tenth of it. */
export function legendAmounts(largest: number): number[] {
  if (largest <= 0) return [];
  const power = 10 ** Math.floor(Math.log10(largest));
  const top = [5, 2, 1].map((n) => n * power).find((v) => v <= largest) ?? power;
  return [top, top / 10];
}
