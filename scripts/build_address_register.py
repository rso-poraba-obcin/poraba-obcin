"""Build the address register that reference-ingest loads: one row per house number in Slovenia.

    python scripts/build_address_register.py address-register.csv.gz

Then load it (docs/geolokacija.md). Repeat a few times a year; the register changes slowly.

Source: Register naslovov, Geodetska uprava Republike Slovenije (GURS), CC BY 4.0. It is taken
from the daily mirror https://github.com/stefanb/gurs-rpe, which already has WGS 84
coordinates; GURS itself needs a browser and only answers in Slovenia.
Needs only the standard library. Downloads about 90 MB.
"""

from __future__ import annotations

import csv
import gzip
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

BASE = "https://raw.githubusercontent.com/stefanb/gurs-rpe/master/data"
FILES = ("NASLOVI_HS.csv", "ULICE.csv", "NASELJA.csv", "POSTNI_OKOLISI.csv", "timestamp.txt")
MIN_ROWS = 500_000  # fewer means that the source changed or a download was cut off


def read(path: Path) -> csv.DictReader:
    return csv.DictReader(path.open(encoding="utf-8-sig", newline=""))


def quoted(text: str) -> str:
    return '"' + text.replace('"', '""') + '"' if "," in text or '"' in text else text


def build(folder: Path, out: Path) -> int:
    streets = {r["EID_ULICA"]: r["NAZIV"] for r in read(folder / "ULICE.csv")}
    places = {r["EID_NASELJE"]: r["NAZIV"] for r in read(folder / "NASELJA.csv")}
    posts = {
        r["EID_POSTNI_OKOLIS"]: (r["SIFRA"], r["NAZIV"])
        for r in read(folder / "POSTNI_OKOLISI.csv")
    }
    rows = 0
    # mtime=0: the same data always gives the same file
    with out.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as packed:
        packed.write(b"postcode,post,street,number,suffix,latitude,longitude\n")
        for r in read(folder / "NASLOVI_HS.csv"):
            # Many places have no streets; their addresses are the place and a number.
            street = streets[r["EID_ULICA"]] if r["EID_ULICA"] else places[r["EID_NASELJE"]]
            postcode, post = posts[r["EID_POSTNI_OKOLIS"]]
            line = (
                f"{postcode},{quoted(post)},{quoted(street)},{r['HS_STEVILKA']},"
                f"{r['HS_DODATEK'].upper()},{float(r['Y']):.6f},{float(r['X']):.6f}\n"
            )
            packed.write(line.encode())
            rows += 1
    return rows


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/build_address_register.py OUTPUT.csv.gz")
    out = Path(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with ThreadPoolExecutor() as pool:
            list(
                pool.map(
                    lambda name: urllib.request.urlretrieve(f"{BASE}/{name}", folder / name), FILES
                )
            )
        rows = build(folder, out)
        updated = datetime.fromtimestamp(int((folder / "timestamp.txt").read_text()), UTC).date()
    if rows < MIN_ROWS:
        out.unlink()
        sys.exit(f"only {rows} addresses, expected at least {MIN_ROWS}")
    print(f"{out}: {rows} addresses, {out.stat().st_size / 1e6:.1f} MB, source_date={updated}")


if __name__ == "__main__":
    main()
