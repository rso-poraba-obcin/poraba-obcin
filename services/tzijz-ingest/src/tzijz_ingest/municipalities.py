"""The 212 Slovenian municipalities: SURS code -> name and UJP tax number.

The rest of the system identifies a municipality by its SURS code (map, population,
boundaries all use it), while UJP TZIJZ identifies a payer by its tax number
(davčna številka). `data/obcine.csv` bridges the two.

Source of the file: SURS PxWeb table 05C4002S (codes and names) joined with the
payer list of the TZIJZ search form (names and tax numbers), matched on name; five
spelling differences were resolved by hand (Kanal, Podčetrtek and the three
"v Slov. goricah" municipalities). Later this reference data moves to reference-ingest.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_CSV = Path(__file__).parent / "data" / "obcine.csv"


@dataclass(frozen=True)
class Municipality:
    sifra: str  # SURS code, e.g. "061"
    naziv: str  # SURS name, e.g. "Ljubljana"
    davcna: str  # tax number used by UJP, e.g. "67593321"


class Municipalities:
    def __init__(self, items: list[Municipality]) -> None:
        self._by_code = {m.sifra: m for m in items}

    @classmethod
    def from_csv(cls, path: Path = _CSV) -> Municipalities:
        with path.open(encoding="utf-8", newline="") as f:
            return cls(
                [Municipality(r["sifra"], r["naziv"], r["davcna"]) for r in csv.DictReader(f)]
            )

    def get(self, sifra: str) -> Municipality | None:
        return self._by_code.get(sifra)

    def __contains__(self, sifra: object) -> bool:
        return sifra in self._by_code

    def __len__(self) -> int:
        return len(self._by_code)

    def codes(self) -> list[str]:
        return sorted(self._by_code)

    def all(self) -> list[Municipality]:
        return [self._by_code[c] for c in self.codes()]


@cache
def default() -> Municipalities:
    return Municipalities.from_csv()
