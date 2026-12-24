"""Read-model shapes returned by the repository (plain data, no ORM)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Totals:
    months: int
    payments: int
    gross: Decimal
    spending: Decimal
    salary: Decimal
    tax: Decimal
    own: Decimal
    construction: Decimal = Decimal(0)  # the part of spending paid to builders


@dataclass(frozen=True)
class MunicipalityTotals:
    obcina: str
    totals: Totals


@dataclass(frozen=True)
class MonthTotals:
    period: str
    totals: Totals


@dataclass(frozen=True)
class YearCoverage:
    year: int
    municipalities: int
    totals: Totals


@dataclass(frozen=True)
class RecipientSpending:
    name: str
    address: str
    payments: int
    amount: Decimal
    months: int


@dataclass(frozen=True)
class YearSpending:
    """A year of one municipality, and the same months of the year before."""

    obcina: str
    year: int
    months: int
    spending: Decimal
    construction: Decimal
    # Only months that both years have: December is large, so a year without it must not be
    # compared with a whole one.
    spending_same_months: Decimal
    construction_same_months: Decimal
    spending_before: Decimal | None
    construction_before: Decimal | None


@dataclass(frozen=True)
class Residents:
    residents: int
    area_km2: float

    @property
    def density(self) -> float:
        return self.residents / self.area_km2


@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float
    source: str  # register or geoapify
    is_approximate: bool
