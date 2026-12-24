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
class Location:
    latitude: float
    longitude: float
    source: str  # register or geoapify
    is_approximate: bool
