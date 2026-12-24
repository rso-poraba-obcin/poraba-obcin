"""Comparing municipalities and years (pure functions)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from statistics import median

from analytics_api.domain import Residents, YearSpending


def similar_to(sifra: str, population: Mapping[str, Residents], limit: int) -> list[str]:
    """The municipalities closest in size and density, closest first.

    Only what a municipality cannot decide counts, not its spending: otherwise comparing the
    spending of "similar" ones would prove itself. Ratios instead of differences, because 1,000
    people more mean little in Maribor and a lot in Hodoš. Density counts half as much.
    """
    own = population[sifra]

    def distance(other: Residents) -> float:
        size = math.log(other.residents / own.residents)
        density = math.log(other.density / own.density)
        return math.hypot(size, density / 2)

    others = [(distance(r), code) for code, r in population.items() if code != sifra]
    return [code for _, code in sorted(others)[:limit]]


@dataclass(frozen=True)
class YearInMunicipality:
    """One year of one municipality. None = cannot be computed."""

    year: int
    months: int
    residents: int | None
    spending: Decimal
    construction: Decimal
    # Against the same months of the year before, 0.25 = a quarter more
    spending_change: float | None
    construction_change: float | None


@dataclass(frozen=True)
class YearTypical:
    """The median municipality: half of them have more, half less."""

    spending_per_resident: float | None
    construction_per_resident: float | None
    spending_change: float | None
    construction_change: float | None


def _change(now: Decimal, before: Decimal | None) -> float | None:
    return float(now / before) - 1 if before and before > 0 else None


def describe(y: YearSpending, residents: Residents | None) -> YearInMunicipality:
    return YearInMunicipality(
        year=y.year,
        months=y.months,
        residents=residents.residents if residents else None,
        spending=y.spending,
        construction=y.construction,
        spending_change=_change(y.spending_same_months, y.spending_before),
        construction_change=_change(y.construction_same_months, y.construction_before),
    )


def typical(rows: Sequence[YearInMunicipality]) -> YearTypical:
    def of(values) -> float | None:
        known = [v for v in values if v is not None]
        return float(median(known)) if known else None

    return YearTypical(
        spending_per_resident=of(
            float(r.spending) / r.residents if r.residents else None for r in rows
        ),
        construction_per_resident=of(
            float(r.construction) / r.residents if r.residents else None for r in rows
        ),
        spending_change=of(r.spending_change for r in rows),
        construction_change=of(r.construction_change for r in rows),
    )
