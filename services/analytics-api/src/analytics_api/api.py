"""REST endpoints for the UI (map, municipality profile)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal

import grpc
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, Field

from analytics_api.adapters.locations import GrpcLocations
from analytics_api.adapters.population import GrpcPopulation
from analytics_api.adapters.repository import SqlAnalytics
from analytics_api.cache import CachedRoute
from analytics_api.comparison import YearInMunicipality, YearTypical, describe, typical
from analytics_api.domain import Location, Totals
from poraba_common.api import API_PREFIX, AppError, problem_responses
from poraba_common.reference import Municipalities
from poraba_common.resilience import CircuitOpenError

router = APIRouter(prefix=API_PREFIX, tags=["spending"], route_class=CachedRoute)

# Not under /api/, so the gateway does not offer it to the public.
internal = APIRouter(prefix="/internal/v1", tags=["internal"])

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


def _locations(request: Request) -> GrpcLocations:
    return request.app.state.locations


def _population(request: Request) -> GrpcPopulation:
    return request.app.state.population


Repo = Annotated[SqlAnalytics, Depends(_repo)]
Registry = Annotated[Municipalities, Depends(_municipalities)]
Locations = Annotated[GrpcLocations, Depends(_locations)]
Population = Annotated[GrpcPopulation, Depends(_population)]
MonthQuery = Annotated[
    int | None, Query(ge=1, le=12, description="Only this month of the year", examples=[9])
]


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
    construction: float = Field(
        description="EUR, the part of `spending` paid to builders, recognised by their name",
        examples=[52113240.7],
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
            construction=_eur(t.construction),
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
                "construction": 194022113.4,
                "spending_share": 0.8328,
            }
        ],
    )


class MunicipalityOut(BaseModel):
    sifra: str = Field(description="SURS code", examples=["061"])
    naziv: str = Field(description="Name", examples=["Ljubljana"])
    residents: int | None = Field(
        description="People living there in that year (SURS); null if not known at the moment",
        examples=[299635],
    )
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
                "construction": 4113240.7,
                "spending_share": 0.9106,
            }
        ],
    )


class ProfileOut(BaseModel):
    sifra: str = Field(description="SURS code", examples=["061"])
    naziv: str = Field(description="Name", examples=["Ljubljana"])
    year: int = Field(description="Calendar year", examples=[2016])
    residents: int | None = Field(
        description="People living there in that year (SURS); null if not known at the moment",
        examples=[299635],
    )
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


async def _spending(repo: SqlAnalytics, sifra: str, year: int, month: int | None) -> Decimal:
    return sum(
        (
            m.totals.spending
            for m in await repo.months(sifra, year)
            if month is None or m.period == f"{year}-{month:02d}"
        ),
        Decimal(0),
    )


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
    repo: Repo, registry: Registry, population: Population, year: YearQuery = None
) -> list[MunicipalityOut]:
    y = await _year(repo, year)
    residents = population.of_year(y)
    data = {m.obcina: m.totals for m in await repo.municipalities(y)}
    return [
        MunicipalityOut(
            sifra=m.sifra,
            naziv=m.naziv,
            residents=residents[m.sifra].residents if m.sifra in residents else None,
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
    sifra: CodePath,
    repo: Repo,
    registry: Registry,
    population: Population,
    year: YearQuery = None,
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
        construction=sum((m.totals.construction for m in months), Decimal(0)),
    )
    residents = population.of_year(y).get(sifra)
    return ProfileOut(
        sifra=sifra,
        naziv=naziv,
        year=y,
        residents=residents.residents if residents else None,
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
    month: MonthQuery = None,
    limit: Annotated[int, Query(ge=1, le=500, description="Most recipients to return")] = 20,
) -> list[RecipientOut]:
    _naziv(registry, sifra)
    y = await _year(repo, year)
    spending = await _spending(repo, sifra, y, month)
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


class TypicalYearOut(BaseModel):
    spending_per_resident: float | None = Field(
        description="EUR per resident in the year", examples=[1312.4]
    )
    construction_per_resident: float | None = Field(
        description="EUR per resident paid to builders", examples=[241.9]
    )
    spending_change: float | None = Field(
        description="Against the same months of the year before, 0.1 = 10% more", examples=[0.11]
    )
    construction_change: float | None = Field(
        description="The same for payments to builders", examples=[0.38]
    )

    @classmethod
    def of(cls, t: YearTypical) -> TypicalYearOut:
        def rounded(v: float | None, digits: int) -> float | None:
            return None if v is None else round(v, digits)

        return cls(
            spending_per_resident=rounded(t.spending_per_resident, 2),
            construction_per_resident=rounded(t.construction_per_resident, 2),
            spending_change=rounded(t.spending_change, 4),
            construction_change=rounded(t.construction_change, 4),
        )


class YearOfMunicipalityOut(TypicalYearOut):
    year: int = Field(description="Calendar year", examples=[2022])
    months: int = Field(description="Months with data", examples=[12])
    residents: int | None = Field(description="People living there (SURS)", examples=[299635])
    spending: float = Field(description="EUR", examples=[439211830.1])
    construction: float = Field(
        description="EUR, the part of `spending` paid to builders", examples=[88211830.1]
    )
    typical: TypicalYearOut = Field(
        description="The median of all municipalities: half of them have more, half less"
    )

    @classmethod
    def of_year(cls, y: YearInMunicipality, t: YearTypical) -> YearOfMunicipalityOut:
        own = TypicalYearOut.of(
            YearTypical(
                float(y.spending) / y.residents if y.residents else None,
                float(y.construction) / y.residents if y.residents else None,
                y.spending_change,
                y.construction_change,
            )
        )
        return cls(
            **own.model_dump(),
            year=y.year,
            months=y.months,
            residents=y.residents,
            spending=_eur(y.spending),
            construction=_eur(y.construction),
            typical=TypicalYearOut.of(t),
        )


@router.get(
    "/municipalities/{sifra}/years",
    response_model=list[YearOfMunicipalityOut],
    summary="All years of a municipality next to the median municipality",
    description="Shows whether spending rises in election years, and whether more than elsewhere. "
    "Changes compare only months that both years have. Builders are recognised by their name, "
    "so the amounts are estimates.",
    responses=problem_responses(_UNKNOWN),
)
async def municipality_years(
    sifra: CodePath, repo: Repo, registry: Registry, population: Population
) -> list[YearOfMunicipalityOut]:
    _naziv(registry, sifra)
    by_year: dict[int, dict[str, YearInMunicipality]] = {}
    for y in await repo.yearly_spending():
        residents = population.of_year(y.year).get(y.obcina)
        by_year.setdefault(y.year, {})[y.obcina] = describe(y, residents)
    return [
        YearOfMunicipalityOut.of_year(rows[sifra], typical(list(rows.values())))
        for _, rows in sorted(by_year.items())
        if sifra in rows
    ]


class PlaceRecipientOut(BaseModel):
    name: str = Field(description="Recipient as written by UJP", examples=["NLB D.D."])
    amount: float = Field(
        description="EUR spent with this recipient at this place", examples=[125000.5]
    )


class PlaceOut(BaseModel):
    latitude: float = Field(description="WGS 84", examples=[46.051389])
    longitude: float = Field(description="WGS 84", examples=[14.500556])
    amount: float = Field(description="EUR, all recipients at this place", examples=[125000.5])
    is_approximate: bool = Field(
        description="True if the street is right, but not exactly the house number",
        examples=[False],
    )
    source: Literal["register", "geoapify"] = Field(
        description="`register`: GURS address register. `geoapify`: Geoapify with OpenStreetMap "
        "data, which must be credited where the place is shown",
        examples=["register"],
    )
    recipients: list[PlaceRecipientOut] = Field(description="Largest amount first")


class RecipientMapOut(BaseModel):
    spending: float = Field(
        description="EUR, all spending of the municipality in that time", examples=[340281059.15]
    )
    located: float = Field(
        description="EUR, the part of `spending` that `places` add up to", examples=[251807983.77]
    )
    places: list[PlaceOut] = Field(description="Largest amount first")


@router.get(
    "/municipalities/{sifra}/recipient-map",
    response_model=RecipientMapOut,
    summary="Where the largest recipients of a municipality's spending are",
    description="The registered addresses of the largest recipients in a year or month, not the "
    "places where the work was done. Left out: private individuals and sole traders, and "
    "addresses that cannot be located reliably (UJP has not written the town since 2018).",
    responses=problem_responses(
        _UNKNOWN,
        _NOTHING_YET,
        (503, "Locations Unavailable", "reference-ingest does not answer, try again later"),
    ),
)
async def recipient_map(
    sifra: CodePath,
    repo: Repo,
    registry: Registry,
    locations: Locations,
    year: YearQuery = None,
    month: MonthQuery = None,
    limit: Annotated[
        int, Query(ge=1, le=1000, description="How many of the largest recipients to look up")
    ] = 200,
) -> RecipientMapOut:
    _naziv(registry, sifra)
    y = await _year(repo, year)
    spending = await _spending(repo, sifra, y, month)
    largest = await repo.recipients_by_address(sifra, y, limit, month)
    try:
        found = await locations.locate([(name, address) for name, address, _ in largest])
    except (grpc.RpcError, CircuitOpenError) as e:
        raise AppError(
            503, "Locations Unavailable", "reference-ingest does not answer, try again later"
        ) from e

    at: dict[tuple[float, float], list[tuple[Location, str, Decimal]]] = {}
    for (name, _, amount), location in zip(largest, found, strict=True):
        if location is not None:
            key = (location.latitude, location.longitude)
            at.setdefault(key, []).append((location, name, amount))
    places = [
        PlaceOut(
            latitude=latitude,
            longitude=longitude,
            amount=_eur(sum((amount for _, _, amount in group), Decimal(0))),
            is_approximate=all(location.is_approximate for location, _, _ in group),
            source="geoapify" if any(p.source == "geoapify" for p, _, _ in group) else "register",
            recipients=[PlaceRecipientOut(name=name, amount=_eur(a)) for _, name, a in group],
        )
        for (latitude, longitude), group in at.items()
    ]
    return RecipientMapOut(
        spending=_eur(spending),
        located=round(sum(p.amount for p in places), 2),
        places=sorted(places, key=lambda p: -p.amount),
    )


class RecipientAddressOut(BaseModel):
    name: str = Field(description="Recipient as written by UJP", examples=["NLB D.D."])
    address: str = Field(
        description="Address as written by UJP; since 2018 without the town",
        examples=["TRG REPUBLIKE 2"],
    )


@internal.get(
    "/municipalities/{sifra}/recipients",
    response_model=list[RecipientAddressOut],
    summary="Every recipient a municipality has ever paid, for reference-ingest",
    description="Spending only. reference-ingest reads this once to locate the recipients of "
    "months whose events are no longer in NATS.",
    responses=problem_responses(_UNKNOWN),
)
async def recipient_addresses(
    sifra: CodePath, repo: Repo, registry: Registry
) -> list[RecipientAddressOut]:
    _naziv(registry, sifra)
    return [
        RecipientAddressOut(name=name, address=address)
        for name, address in await repo.recipient_addresses(sifra)
    ]
