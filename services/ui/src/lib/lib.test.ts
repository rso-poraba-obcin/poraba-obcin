import { describe, expect, it } from "vitest";
import { withoutMonth } from "../components/Filters";
import { defaultYear, type Year } from "./api";
import { count, fold, monthLong, monthShort } from "./format";
import { buildMap, type ObcineGeoJson } from "./geo";
import { readableAddress, readableName, readablePurpose } from "./names";
import { logScale, niceTicks, rampColour, spacedTicks } from "./scale";

describe("logarithmic scale", () => {
  const scale = logScale([400_000, 15_400_000, 30_800_000, 340_000_000]);

  it("moves by the same amount for every doubling", () => {
    const step = (v: number) => scale.position(2 * v) - scale.position(v);
    expect(step(1e6)).toBeCloseTo(step(15.4e6));
    expect(step(15.4e6)).toBeGreaterThan(0.1);
    expect(scale.position(400_000)).toBe(0);
    expect(scale.position(340_000_000)).toBe(1);
  });

  it("has round ticks inside the range", () => {
    expect(scale.ticks).toEqual([5e5, 1e6, 2e6, 5e6, 1e7, 2e7, 5e7, 1e8, 2e8]);
    expect(logScale([0.014, 0.19]).ticks).toEqual([0.02, 0.05, 0.1]);
  });

  it("survives zeros, one value and no values", () => {
    expect(logScale([0, 10, 100]).position(0)).toBe(0);
    expect(logScale([5]).position(5)).toBe(0);
    expect(logScale([]).position(5)).toBe(0);
  });

  it("interpolates the colour ramp and clamps outside it", () => {
    expect(rampColour(0)).toBe("rgb(255, 248, 184)");
    expect(rampColour(2)).toBe("rgb(6, 11, 42)");
  });
});

it("niceTicks covers the maximum with round steps", () => {
  expect(niceTicks(43_800_000)).toEqual([0, 2e7, 4e7, 6e7]);
  expect(niceTicks(100)).toEqual([0, 25, 50, 75, 100]);
  expect(niceTicks(0)).toEqual([0]);
});

it("formats numbers and months, folds diacritics", () => {
  expect(count(8850)).toBe("8.850");
  expect(monthLong("2016-03")).toBe("marec 2016");
  expect(monthShort("2016-08")).toBe("avg");
  expect(fold(" Šenčur ")).toBe("sencur");
});

it("defaultYear prefers the best covered year, then the latest", () => {
  const year = (y: number, months: number) => ({ year: y, totals: { months } }) as Year;
  expect(defaultYear([])).toBeNull();
  expect(defaultYear([year(2016, 2544), year(2017, 1)])).toBe(2016);
  expect(defaultYear([year(2016, 2544), year(2017, 2544)])).toBe(2017);
});

it("buildMap keeps north up and places the centroid inside", () => {
  const square = (sifra: string, lat: number): ObcineGeoJson["features"][number] => ({
    properties: { sifra, naziv: sifra },
    geometry: {
      type: "Polygon",
      coordinates: [
        [
          [14, lat],
          [15, lat],
          [15, lat + 1],
          [14, lat + 1],
          [14, lat],
        ],
      ],
    },
  });
  const map = buildMap({ attribution: "", features: [square("001", 45), square("002", 46)] });
  const [south, north] = map.shapes;
  expect(north.cy).toBeLessThan(south.cy);
  expect(south.cx).toBeCloseTo(map.width / 2, 0);
});

it("withoutMonth keeps the other filters", () => {
  expect(withoutMonth("?leto=2016&mesec=9&kazalnik=stevilo")).toBe("leto=2016&kazalnik=stevilo");
});

it("spacedTicks keeps legend labels apart", () => {
  const scale = logScale([405_000, 340_000_000]);
  const at = spacedTicks(scale).map(scale.position);
  expect(at.length).toBeGreaterThanOrEqual(3);
  for (let i = 1; i < at.length; i++) expect(at[i] - at[i - 1]).toBeGreaterThanOrEqual(0.135);
});

it.each([
  ["OSNOVNA ŠOLA LESKOVEC PRI KRŠKEM", "Osnovna šola Leskovec pri Krškem"],
  ["UNICREDIT BANKA SLOVENIJA D.D.", "Unicredit banka Slovenija d.d."],
  ["SID BANKA, D.D., LJUBLJANA", "SID banka, d.d., Ljubljana"],
  ["LPP D.O.O.", "LPP d.o.o."],
  ["MKL", "MKL"],
  ["CUDV DRAGA", "CUDV Draga"],
  ["JANEZ NOVAK S.P.", "Janez Novak s.p."],
  ["MESTNA OBČINA NOVO MESTO", "Mestna občina Novo mesto"],
])("readableName(%s)", (original, expected) => {
  expect(readableName(original)).toBe(expected);
  expect(readableName(original).toUpperCase()).toBe(original);
});

it("reads addresses and purposes", () => {
  expect(readableAddress("LESKOVŠKA CESTA 002A, 8270 KRŠKO")).toBe(
    "Leskovška cesta 2A, 8270 Krško",
  );
  expect(readableAddress("DUNAJSKA CESTA 021, 1000 LJUBLJANA")).toBe(
    "Dunajska cesta 21, 1000 Ljubljana",
  );
  expect(readablePurpose("PLAČILO OBROKA KREDITA/ZAVAROVANJA")).toBe(
    "Plačilo obroka kredita/zavarovanja",
  );
});
