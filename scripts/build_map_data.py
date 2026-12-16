"""Build the municipality map layer for the UI (GeoJSON, WGS84, simplified).

Source: GURS, Register prostorskih enot (RPE), layer "občine", public download from
https://ipi.eprostor.gov.si/jgp (group "Prostorske enote, ulice"). Attribution: GURS.

Standard library only, so it runs anywhere:

    python scripts/build_map_data.py                       # download from GURS, build
    python scripts/build_map_data.py --input rpe.zip       # use an already downloaded zip
    python scripts/build_map_data.py --tolerance 150       # coarser borders (metres)

Steps
1. Read the polygons (ESRI shapefile, D96/TM = EPSG:3794) and attributes (SIFRA = SURS
   municipality code, NAZIV = name).
2. Simplify topology-aware: rings are cut into arcs at junctions (points where the set of
   neighbouring municipalities changes); every shared border is simplified ONCE
   (Douglas-Peucker) and reused by both neighbours, so no gaps or overlaps appear.
3. Reproject to WGS84 longitude/latitude (inverse Transverse Mercator; ETRS89 ~ WGS84
   within a metre), round to 5 decimals (~1 m), write RFC 7946 GeoJSON.
"""

from __future__ import annotations

import argparse
import io
import itertools
import json
import math
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "services" / "ui" / "public" / "obcine.geojson"
JGP = "https://ipi.eprostor.gov.si/jgp-service-api/display-views/groups/119/composite-products/12/file?filterParam=DRZAVA&filterValue=1"

Point = tuple[float, float]

# --------------------------------------------------------------------------- input


def download() -> bytes:
    """GURS returns a short-lived signed URL first, then the zip (~55 MB, all RPE layers)."""
    with urllib.request.urlopen(JGP, timeout=60) as r:
        url = json.load(r)["url"]
    with urllib.request.urlopen(url, timeout=600) as r:
        return r.read()


def municipality_layer(outer_zip: bytes) -> dict[str, bytes]:
    """Return {'.shp': ..., '.dbf': ...} of the 'obcine' layer (zip inside zip)."""
    with zipfile.ZipFile(io.BytesIO(outer_zip)) as z:
        inner_name = next(n for n in z.namelist() if "obcine" in n.lower())
        inner = z.read(inner_name)
    with zipfile.ZipFile(io.BytesIO(inner)) as z:
        files = {Path(n).suffix.lower(): z.read(n) for n in z.namelist()}
    return {k: files[k] for k in (".shp", ".dbf")}


def read_dbf(data: bytes) -> list[dict[str, str]]:
    n, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        d = data[pos : pos + 32]
        fields.append((d[:11].split(b"\0")[0].decode(), d[16]))
        pos += 32
    rows = []
    for i in range(n):
        rec = data[hlen + i * rlen : hlen + (i + 1) * rlen]
        if rec[:1] == b"*":
            continue
        row, p = {}, 1
        for name, length in fields:
            row[name] = rec[p : p + length].decode("utf-8", "replace").strip(" \0")
            p += length
        rows.append(row)
    return rows


def read_shp_polygons(data: bytes) -> list[list[list[Point]]]:
    """One list of rings (closed point lists) per record."""
    out, pos = [], 100
    while pos < len(data):
        _, length = struct.unpack(">ii", data[pos : pos + 8])
        rec = data[pos + 8 : pos + 8 + length * 2]
        pos += 8 + length * 2
        if struct.unpack("<i", rec[:4])[0] != 5:  # 5 = Polygon
            out.append([])
            continue
        nparts, npoints = struct.unpack("<ii", rec[36:44])
        parts = list(struct.unpack(f"<{nparts}i", rec[44 : 44 + 4 * nparts]))
        base = 44 + 4 * nparts
        pts = [
            struct.unpack("<dd", rec[base + 16 * i : base + 16 * (i + 1)]) for i in range(npoints)
        ]
        bounds = [*parts, npoints]
        out.append([pts[bounds[k] : bounds[k + 1]] for k in range(nparts)])
    return out


# --------------------------------------------------------------------------- topology


def open_ring(ring: list[Point]) -> list[Point]:
    return ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring


def find_junctions(rings: list[list[Point]]) -> set[Point]:
    """A point is a junction if it is seen with more than one pair of neighbours."""
    seen: dict[Point, tuple[Point, Point]] = {}
    junctions: set[Point] = set()
    for ring in rings:
        n = len(ring)
        for i, p in enumerate(ring):
            pair = (ring[i - 1], ring[(i + 1) % n])
            first = seen.setdefault(p, pair)
            if first != pair and first != pair[::-1]:
                junctions.add(p)
    return junctions


def cut_into_arcs(ring: list[Point], junctions: set[Point]) -> list[list[Point]]:
    idx = [i for i, p in enumerate(ring) if p in junctions]
    if not idx:  # isolated ring (island, or an enclave shared with one neighbour)
        start = min(range(len(ring)), key=ring.__getitem__)
        r = ring[start:] + ring[:start]
        return [[*r, r[0]]]
    r = ring[idx[0] :] + ring[: idx[0]]
    cuts = [i - idx[0] for i in idx] + [len(ring)]
    r = [*r, r[0]]
    return [r[cuts[k] : cuts[k + 1] + 1] for k in range(len(cuts) - 1)]


def canonical(arc: list[Point]) -> tuple[tuple[Point, ...], bool]:
    rev = arc[::-1]
    if arc[0] == arc[-1]:  # closed arc: also normalise the start point
        body = arc[:-1]
        start = min(range(len(body)), key=body.__getitem__)
        fwd = body[start:] + body[:start]
        bwd = (fwd[:1] + fwd[1:][::-1]) if len(fwd) > 1 else fwd
        a, b = [*fwd, fwd[0]], [*bwd, bwd[0]]
        return (tuple(a), False) if a <= b else (tuple(b), True)
    return (tuple(arc), False) if arc <= rev else (tuple(rev), True)


def _dist(p: Point, a: Point, b: Point) -> float:
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == dy == 0:
        return math.hypot(x - x1, y - y1)
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))


def simplify(arc: tuple[Point, ...], tolerance: float) -> list[Point]:
    """Douglas-Peucker; always keeps the endpoints and the farthest interior point, so a
    ring made of two arcs never collapses into a line."""
    n = len(arc)
    if n <= 2:
        return list(arc)
    keep = [False] * n
    keep[0] = keep[-1] = True
    a, b = arc[0], arc[-1]
    far = max(
        range(1, n - 1),
        key=lambda i: (
            _dist(arc[i], a, b) if a != b else math.hypot(arc[i][0] - a[0], arc[i][1] - a[1])
        ),
    )
    keep[far] = True
    stack = [(0, far), (far, n - 1)]
    while stack:
        i, j = stack.pop()
        best, best_d = -1, tolerance
        for k in range(i + 1, j):
            d = _dist(arc[k], arc[i], arc[j])
            if d > best_d:
                best, best_d = k, d
        if best >= 0:
            keep[best] = True
            stack += [(i, best), (best, j)]
    return [p for p, k in zip(arc, keep, strict=True) if k]


# --------------------------------------------------------------------------- geometry


def signed_area(ring: list[Point]) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in itertools.pairwise(ring)) / 2


def contains(ring: list[Point], p: Point) -> bool:
    x, y = p
    inside = False
    for (x1, y1), (x2, y2) in itertools.pairwise(ring):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def d96tm_to_wgs84(e: float, n: float) -> Point:
    """Inverse Transverse Mercator, GRS80, D96/TM parameters (EPSG:3794)."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, lon0, fe, fn = 0.9999, math.radians(15), 500000.0, -5000000.0
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    x, m = e - fe, (n - fn) / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    s, c, t = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    c1, t1 = ep2 * c * c, t * t
    n1 = a / math.sqrt(1 - e2 * s * s)
    r1 = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    d = x / (n1 * k0)
    lat = phi1 - (n1 * t / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon = (
        lon0
        + (
            d
            - (1 + 2 * t1 + c1) * d**3 / 6
            + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
        )
        / c
    )
    return math.degrees(lon), math.degrees(lat)


# --------------------------------------------------------------------------- build


def build(layer: dict[str, bytes], tolerance: float) -> dict:
    attrs = read_dbf(layer[".dbf"])
    polys = read_shp_polygons(layer[".shp"])
    if len(attrs) != len(polys):
        raise SystemExit(f"dbf has {len(attrs)} rows but shp {len(polys)} shapes")

    rings_by_feature = [[open_ring(r) for r in rings] for rings in polys]
    junctions = find_junctions([r for rings in rings_by_feature for r in rings])
    cache: dict[tuple[Point, ...], list[Point]] = {}

    def simplified_ring(ring: list[Point]) -> list[Point]:
        out: list[Point] = []
        for arc in cut_into_arcs(ring, junctions):
            key, reversed_ = canonical(arc)
            if key not in cache:
                cache[key] = simplify(key, tolerance)
            pts = cache[key][::-1] if reversed_ else cache[key]  # keeps this ring's direction
            out.extend(pts if not out else pts[1:])
        if out[0] != out[-1]:
            out.append(out[0])
        return out

    features = []
    for row, rings in zip(attrs, rings_by_feature, strict=True):
        simple = [simplified_ring(r) for r in rings]
        simple = [r for r in simple if len(set(r)) >= 3]
        # Shapefile: exterior rings clockwise (negative area), holes counter-clockwise.
        outers = [r for r in simple if signed_area(r) < 0]
        holes = [r for r in simple if signed_area(r) >= 0]
        polygons: list[list[list[Point]]] = [[o] for o in outers]
        for h in holes:
            owner = next((p for p in polygons if contains(p[0], h[0])), None)
            (owner or polygons[0]).append(h)
        coords = []
        for poly in polygons:
            # RFC 7946: exterior counter-clockwise, holes clockwise -> reverse every ring.
            coords.append(
                [[[round(v, 5) for v in d96tm_to_wgs84(*p)] for p in ring[::-1]] for ring in poly]
            )
        geometry = (
            {"type": "Polygon", "coordinates": coords[0]}
            if len(coords) == 1
            else {"type": "MultiPolygon", "coordinates": coords}
        )
        features.append(
            {
                "type": "Feature",
                "properties": {"sifra": row["SIFRA"].zfill(3), "naziv": row["NAZIV"]},
                "geometry": geometry,
            }
        )
    features.sort(key=lambda f: f["properties"]["sifra"])
    print(
        f"{len(features)} municipalities, {len(junctions)} junctions, {len(cache)} arcs, "
        f"tolerance {tolerance} m",
        file=sys.stderr,
    )
    return {
        "type": "FeatureCollection",
        "attribution": "Vir: GURS, Register prostorskih enot",
        "features": features,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", type=Path, help="RPE zip from GURS (default: download)")
    ap.add_argument("--output", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--tolerance", type=float, default=80.0, help="metres (default 80)")
    args = ap.parse_args()

    raw = args.input.read_bytes() if args.input else download()
    fc = build(municipality_layer(raw), args.tolerance)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(fc, ensure_ascii=False, separators=(",", ":"))
    args.output.write_text(text, encoding="utf-8")
    print(f"wrote {args.output} ({len(text.encode()) / 1024:.0f} KiB)", file=sys.stderr)


if __name__ == "__main__":
    main()
