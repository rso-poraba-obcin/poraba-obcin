/** GeoJSON -> SVG paths. Slovenia is small enough for an equirectangular projection
 *  (longitude scaled by the cosine of the middle latitude), so no map library is needed. */
import { useMemo } from "react";
import { useGet } from "./api";

export type Point = [number, number];
type Ring = Point[];
type Geometry =
  { type: "Polygon"; coordinates: Ring[] } | { type: "MultiPolygon"; coordinates: Ring[][] };

export interface ObcineGeoJson {
  attribution: string;
  features: { properties: { sifra: string; naziv: string }; geometry: Geometry }[];
}

export interface Shape {
  sifra: string;
  naziv: string;
  d: string;
  /** Centroid of the largest polygon. */
  cx: number;
  cy: number;
  box: Box;
  /** All borders in map units, holes included. */
  rings: Ring[];
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface MapGeometry {
  width: number;
  height: number;
  shapes: Shape[];
  /** [longitude, latitude] -> map units. */
  project: (p: Point) => Point;
}

/** Is the point inside the shape? Even-odd rule, so holes count as outside. */
export function contains(shape: Shape, [x, y]: Point): boolean {
  let inside = false;
  for (const ring of shape.rings)
    for (let i = 0; i < ring.length - 1; i++) {
      const [x1, y1] = ring[i];
      const [x2, y2] = ring[i + 1];
      if (y1 > y !== y2 > y && x < x1 + ((x2 - x1) * (y - y1)) / (y2 - y1)) inside = !inside;
    }
  return inside;
}

/** The part of the map around `box`, with a margin and the proportions of the whole map. */
export function zoomTo(box: Box, map: { width: number; height: number }): Box {
  const width = Math.min(
    map.width,
    1.2 * Math.max(box.width, (box.height * map.width) / map.height),
  );
  const height = (width * map.height) / map.width;
  return {
    x: box.x + box.width / 2 - width / 2,
    y: box.y + box.height / 2 - height / 2,
    width,
    height,
  };
}

const polygons = (g: Geometry): Ring[][] =>
  g.type === "Polygon" ? [g.coordinates] : g.coordinates;

function centroid(ring: Ring): { area: number; x: number; y: number } {
  let a = 0;
  let x = 0;
  let y = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [x0, y0] = ring[i];
    const [x1, y1] = ring[i + 1];
    const cross = x0 * y1 - x1 * y0;
    a += cross;
    x += (x0 + x1) * cross;
    y += (y0 + y1) * cross;
  }
  return { area: Math.abs(a / 2), x: x / (3 * a), y: y / (3 * a) };
}

export function buildMap(geo: ObcineGeoJson, width = 1000, pad = 4): MapGeometry {
  let [minLon, minLat, maxLon, maxLat] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const f of geo.features)
    for (const poly of polygons(f.geometry))
      for (const [lon, lat] of poly[0]) {
        minLon = Math.min(minLon, lon);
        maxLon = Math.max(maxLon, lon);
        minLat = Math.min(minLat, lat);
        maxLat = Math.max(maxLat, lat);
      }
  const kx = Math.cos((((minLat + maxLat) / 2) * Math.PI) / 180);
  const scale = (width - 2 * pad) / ((maxLon - minLon) * kx);
  const project = ([lon, lat]: Point): Point => [
    pad + (lon - minLon) * kx * scale,
    pad + (maxLat - lat) * scale,
  ];

  const shapes = geo.features.map((f) => {
    const projected = polygons(f.geometry).map((poly) => poly.map((ring) => ring.map(project)));
    const rings = projected.flat();
    const d = rings
      .map((ring) => `M${ring.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}Z`)
      .join("");
    const main = projected.map((p) => centroid(p[0])).reduce((a, b) => (b.area > a.area ? b : a));
    const points = projected.flatMap((poly) => poly[0]);
    const xs = points.map((p) => p[0]);
    const ys = points.map((p) => p[1]);
    const [x, y] = [Math.min(...xs), Math.min(...ys)];
    const box = { x, y, width: Math.max(...xs) - x, height: Math.max(...ys) - y };
    return { ...f.properties, d, cx: main.x, cy: main.y, box, rings };
  });
  return { width, height: 2 * pad + (maxLat - minLat) * scale, shapes, project };
}

/** The municipality map, loaded once and then served from the browser cache. */
export function useMapGeometry() {
  const geo = useGet<ObcineGeoJson>("/obcine.geojson");
  const map = useMemo(() => (geo.data ? buildMap(geo.data) : null), [geo.data]);
  return { map, geo };
}
