"""REST endpoints for the UI (map, municipality profile)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field

from analytics_api.adapters.repository import SqlAnalytics
from analytics_api.cache import CachedRoute
from analytics_api.domain import Totals
from poraba_common.api import API_PREFIX, AppError, problem_responses
from poraba_common.reference import Municipalities

router = APIRouter(prefix=API_PREFIX, tags=["spending"], route_class=CachedRoute)

YearQuery = Annotated[
    int | None, Query(ge=2000, le=2100, description="Calendar year; default = latest with data")
]
_NOTHING_YET = (404, "No Data", "no spending data has been processed yet")
_UNKNOWN = (404, "Not Found", "no municipality with SURS code 999")
CodePath = Annotated[str, Path(pattern=r"^\d{3}$", description="SURS code", examples=["061"])]


def _repo(request: Request) -> SqlAnalytics:
    return request.app.state.analytics


def _municipalities(request: Request) -> Municipalities:
    return request.app.state.municipalities


Repo = Annotated[SqlAnalytics, Depends(_repo)]
Registry = Annotated[Municipalities, Depends(_municipalities)]


def _eur(v: Decimal | None) -> float:
    return round(float(v or 0), 2)


class TotalsOut(BaseModel):
    months: int = Field(description="Months with data", examples=[12])
    payments: int = Field(description="Number of payments (all categories)", examples=[58889])
    gross: float = Field(description="EUR, all payments", examples=[369890315.16])
    spending: float = Field(
        description="EUR, net: without salaries, taxes and own transfers", examples=[340281059.15]
    )
    salary: float = Field(description="EUR, salaries", examples=[9978078.02])
    tax: float = Field(description="EUR, taxes and contributions", examples=[17310322.18])
    own: float = Field(
        description="EUR, transfers to own accounts and deposits", examples=[2320855.81]
    )
    spending_share: float = Field(description="spending / gross, 0..1", examples=[0.92])

    @classmethod
    def of(cls, t: Totals) -> TotalsOut:
        return cls(
            months=t.months,
            payments=t.payments or 0,
            gross=_eur(t.gross),
            spending=_eur(t.spending),
            salary=_eur(t.salary),
            tax=_eur(t.tax),
            own=_eur(t.own),
            spending_share=round(float(t.spending / t.gross), 4) if t.gross else 0.0,
        )


class YearOut(BaseModel):
    year: int = Field(description="Calendar year", examples=[2016])
    municipalities: int = Field(
        description="Municipalities with at least one month of data", examples=[212]
    )
    totals: TotalsOut = Field(
        description="All municipalities together",
        examples=[
            {
                "months": 2544,
                "payments": 1125762,
                "gross": 2407493487.49,
                "spending": 2004861355.58,
                "salary": 88662194.91,
                "tax": 124018182.85,
                "own": 189951754.15,
                "spending_share": 0.8328,
            }
        ],
    )


class MunicipalityOut(BaseModel):
    sifra: str = Field(description="SURS code", examples=["061"])
    naziv: str = Field(description="Name", examples=["Ljubljana"])
    totals: TotalsOut | None = Field(description="None if there is no data for the year")


class MonthOut(BaseModel):
    period: str = Field(description="Month, YYYY-MM", examples=["2016-01"])
    totals: TotalsOut = Field(
        description="Totals of the month",
        examples=[
            {
                "months": 1,
                "payments": 3933,
                "gross": 35714044.32,
                "spending": 32519715.93,
                "salary": 805928.31,
                "tax": 2199251.23,
                "own": 189148.85,
                "spending_share": 0.9106,
            }
        ],
    )


class ProfileOut(BaseModel):
    sifra: str = Field(description="SURS code", examples=["061"])
    naziv: str = Field(description="Name", examples=["Ljubljana"])
    year: int = Field(description="Calendar year", examples=[2016])
    totals: TotalsOut = Field(description="Totals of the year")
    months: list[MonthOut] = Field(description="Months with data, in order")


class RecipientOut(BaseModel):
    name: str = Field(
        description="Recipient as written by UJP", examples=["UNICREDIT BANKA SLOVENIJA D.D."]
    )
    address: str = Field(
        description="Address of the recipient", examples=["ŠMARTINSKA CESTA 140, 1000 LJUBLJANA"]
    )
    payments: int = Field(description="Number of payments", examples=[204])
    amount: float = Field(
        description="EUR spent with this recipient in the year or month", examples=[72341294.99]
    )
    months: int = Field(description="Months in which the recipient was paid", examples=[12])
    share: float = Field(
        description="Share of the municipality's spending in that time, 0..1", examples=[0.2126]
    )


async def _year(repo: SqlAnalytics, year: int | None) -> int:
    if year is not None:
        return year
    years = await repo.years()
    if not years:
        raise AppError(404, "No Data", "no spending data has been processed yet")
    return years[-1].year


def _naziv(registry: Municipalities, sifra: str) -> str:
    m = registry.get(sifra)
    if m is None:
        raise AppError(404, "Not Found", f"no municipality with SURS code {sifra}")
    return m.naziv


@router.get("/years", response_model=list[YearOut], summary="Years with data and national totals")
async def years(repo: Repo) -> list[YearOut]:
    return [
        YearOut(year=y.year, municipalities=y.municipalities, totals=TotalsOut.of(y.totals))
        for y in await repo.years()
    ]


@router.get(
    "/municipalities",
    response_model=list[MunicipalityOut],
    summary="All 212 municipalities with their totals for a year (map data)",
    responses=problem_responses(_NOTHING_YET),
)
async def municipalities(
    repo: Repo, registry: Registry, year: YearQuery = None
) -> list[MunicipalityOut]:
    y = await _year(repo, year)
    data = {m.obcina: m.totals for m in await repo.municipalities(y)}
    return [
        MunicipalityOut(
            sifra=m.sifra,
            naziv=m.naziv,
            totals=TotalsOut.of(data[m.sifra]) if m.sifra in data else None,
        )
        for m in registry.all()
    ]


@router.get(
    "/municipalities/{sifra}",
    response_model=ProfileOut,
    summary="One municipality: year totals and month by month",
    responses=problem_responses(_UNKNOWN, (404, "No Data", "no data for Ljubljana in 2015")),
)
async def profile(
    sifra: CodePath, repo: Repo, registry: Registry, year: YearQuery = None
) -> ProfileOut:
    naziv = _naziv(registry, sifra)
    y = await _year(repo, year)
    months = await repo.months(sifra, y)
    if not months:
        raise AppError(404, "No Data", f"no data for {naziv} in {y}")
    total = Totals(
        months=len(months),
        payments=sum(m.totals.payments for m in months),
        gross=sum((m.totals.gross for m in months), Decimal(0)),
        spending=sum((m.totals.spending for m in months), Decimal(0)),
        salary=sum((m.totals.salary for m in months), Decimal(0)),
        tax=sum((m.totals.tax for m in months), Decimal(0)),
        own=sum((m.totals.own for m in months), Decimal(0)),
    )
    return ProfileOut(
        sifra=sifra,
        naziv=naziv,
        year=y,
        totals=TotalsOut.of(total),
        months=[MonthOut(period=m.period, totals=TotalsOut.of(m.totals)) for m in months],
    )


@router.get(
    "/municipalities/{sifra}/recipients",
    response_model=list[RecipientOut],
    summary="Largest recipients of a municipality's spending in a year or month",
    description="Spending only (salaries, taxes and own transfers excluded). Recipients are "
    "grouped by name as UJP writes it; private individuals appear as 'FIZIČNA OSEBA'.",
    responses=problem_responses(_UNKNOWN, _NOTHING_YET),
)
async def recipients(
    sifra: CodePath,
    repo: Repo,
    registry: Registry,
    year: YearQuery = None,
    month: Annotated[
        int | None, Query(ge=1, le=12, description="Only this month of the year", examples=[9])
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500, description="Most recipients to return")] = 20,
) -> list[RecipientOut]:
    _naziv(registry, sifra)
    y = await _year(repo, year)
    months = await repo.months(sifra, y)
    if month is not None:
        months = [m for m in months if m.period == f"{y}-{month:02d}"]
    spending = sum((m.totals.spending for m in months), Decimal(0))
    return [
        RecipientOut(
            name=r.name,
            address=r.address,
            payments=r.payments,
            amount=_eur(r.amount),
            months=r.months,
            share=round(float(r.amount / spending), 4) if spending else 0.0,
        )
        for r in await repo.recipients(sifra, y, limit, month)
    ]
