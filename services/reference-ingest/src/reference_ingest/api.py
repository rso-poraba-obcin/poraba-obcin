from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, Field

from poraba_common.api import API_PREFIX, AppError, problem_responses
from poraba_common.resilience import CircuitOpenError
from reference_ingest.adapters.population import SqlPopulation
from reference_ingest.adapters.repository import SqlRecipients, SqlRegister
from reference_ingest.application import (
    ImportAlreadyRunning,
    ImportJob,
    ImportRecipients,
    ImportState,
    InvalidRegister,
    LoadRegister,
)
from reference_ingest.config import Settings
from reference_ingest.domain import (
    Outcome,
    PopulationState,
    Recipient,
    RegisterLoad,
    Source,
    Status,
)
from reference_ingest.population import IncompletePopulation, RefreshPopulation

recipients_router = APIRouter(prefix=f"{API_PREFIX}/recipients", tags=["recipients"])
register_router = APIRouter(prefix=f"{API_PREFIX}/register", tags=["register"])
population_router = APIRouter(prefix=f"{API_PREFIX}/population", tags=["population"])
imports_router = APIRouter(prefix=f"{API_PREFIX}/imports", tags=["imports"])


def _recipients(request: Request) -> SqlRecipients:
    return request.app.state.recipients


def _register(request: Request) -> SqlRegister:
    return request.app.state.register


def _load(request: Request) -> LoadRegister:
    return request.app.state.load_register


def _import(request: Request) -> ImportRecipients:
    return request.app.state.import_recipients


def _settings(request: Request) -> Settings:
    return request.app.state.settings


Recipients = Annotated[SqlRecipients, Depends(_recipients)]


# --------------------------------------------------------------------------- recipients


class RecipientOut(BaseModel):
    name: str = Field(description="Recipient as written by UJP", examples=["NLB D.D."])
    address: str = Field(description="Address as written by UJP", examples=["TRG REPUBLIKE 2"])
    status: Status = Field(
        description="`waiting`: not looked up yet. `not_found`: no reliable result, e.g. the "
        "street is in several towns. `unsupported`: no house number, or a foreign address.",
        examples=["located"],
    )
    latitude: float | None = Field(description="WGS 84", examples=[46.050403])
    longitude: float | None = Field(description="WGS 84", examples=[14.500917])
    source: Source | None = Field(description="Who knew the location", examples=["register"])
    is_approximate: bool = Field(
        description="Right street, but not exactly this house number", examples=[False]
    )

    @classmethod
    def of(cls, r: Recipient, o: Outcome) -> RecipientOut:
        at = o.location
        return cls(
            name=r.name,
            address=r.address,
            status=o.status,
            latitude=at and at.latitude,
            longitude=at and at.longitude,
            source=at and at.source,
            is_approximate=bool(at and at.is_approximate),
        )


class CountOut(BaseModel):
    status: Status = Field(description="Status", examples=["located"])
    source: Source | None = Field(description="Who knew the location", examples=["register"])
    is_approximate: bool = Field(description="Not exactly this house number", examples=[False])
    recipients: int = Field(description="Number of recipients", examples=[26772])


class SummaryOut(BaseModel):
    counts: list[CountOut] = Field(description="Recipients by status, source and precision")
    geoapify_requests_today: int = Field(
        description="Places Geoapify was asked about today (UTC)", examples=[250]
    )
    geoapify_daily_limit: int = Field(description="Most requests per day", examples=[2500])
    geoapify_active: bool = Field(
        description="An API key is set and the feature switch is on", examples=[True]
    )


@recipients_router.get(
    "", response_model=list[RecipientOut], summary="Collected recipients and their locations"
)
async def list_recipients(
    repo: Recipients,
    status: Annotated[
        Status | None, Query(description="Only this status", examples=["not_found"])
    ] = None,
    source: Annotated[
        Source | None, Query(description="Only from this source", examples=["geoapify"])
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="Most rows to return")] = 50,
) -> list[RecipientOut]:
    return [RecipientOut.of(r, o) for r, o in await repo.list(status, source, limit)]


@recipients_router.get("/summary", response_model=SummaryOut, summary="Progress of the lookup")
async def summary(
    repo: Recipients, settings: Annotated[Settings, Depends(_settings)]
) -> SummaryOut:
    return SummaryOut(
        counts=[
            CountOut(status=status, source=source, is_approximate=approximate, recipients=n)
            for status, source, approximate, n in await repo.counts()
        ],
        geoapify_requests_today=await repo.requests_on(datetime.now(UTC).date()),
        geoapify_daily_limit=settings.geoapify_daily_limit,
        geoapify_active=bool(settings.geoapify_api_key) and settings.geoapify_enabled,
    )


# --------------------------------------------------------------------------- register


class RegisterOut(BaseModel):
    source_date: date = Field(description="Date of the GURS data", examples=["2026-12-20"])
    addresses: int = Field(description="Addresses in the register", examples=[579504])
    sha256: str = Field(
        description="Hash of the file",
        examples=["9f2b5f0c5d0c0f6f3a1f0a3f2f6f6d3c1e7b8a9d4c5e6f708192a3b4c5d6e7f8"],
    )
    blob_path: str = Field(
        description="Where the file is archived",
        examples=["address-register/2026-12-20/9f2b5f0c5d0c0f6f.csv.gz"],
    )
    loaded_at: datetime = Field(
        description="When it was loaded, UTC", examples=["2026-12-24T12:00:00Z"]
    )

    @classmethod
    def of(cls, load: RegisterLoad) -> RegisterOut:
        return cls(
            source_date=load.source_date,
            addresses=load.row_count,
            sha256=load.sha256,
            blob_path=load.blob_path,
            loaded_at=load.loaded_at,
        )


@register_router.get(
    "",
    response_model=RegisterOut,
    summary="The address register in use",
    responses=problem_responses((404, "Not Found", "no address register has been loaded yet")),
)
async def get_register(register: Annotated[SqlRegister, Depends(_register)]) -> RegisterOut:
    if (load := await register.latest()) is None:
        raise AppError(404, "Not Found", "no address register has been loaded yet")
    return RegisterOut.of(load)


@register_router.put(
    "",
    response_model=RegisterOut,
    summary="Load a new address register",
    description="The body is the file from `scripts/build_address_register.py`. It is archived in "
    "blob storage and replaces the register; then all recipients are matched again. If the file "
    "is not valid, the old register stays. Takes about ten seconds.",
    responses=problem_responses(
        (422, "Invalid Register", "only 1200 addresses, expected at least 500000")
    ),
)
async def put_register(
    load: Annotated[LoadRegister, Depends(_load)],
    source_date: Annotated[
        date, Query(description="Date of the GURS data", examples=["2026-12-20"])
    ],
    body: Annotated[bytes, Body(media_type="application/gzip", description="Gzipped CSV")],
) -> RegisterOut:
    try:
        return RegisterOut.of(await load(body, source_date))
    except InvalidRegister as exc:
        raise AppError(422, "Invalid Register", str(exc)) from exc


# --------------------------------------------------------------------------- population


class PopulationOut(BaseModel):
    counted_on: date = Field(
        description="Day of the newest numbers, 1 January or 1 July", examples=["2026-07-01"]
    )
    municipalities: int = Field(description="Municipalities with a number", examples=[212])
    residents: int = Field(description="People in all of them", examples=[2138751])
    loaded_at: datetime = Field(
        description="When SURS was last asked, UTC", examples=["2026-12-24T16:00:00Z"]
    )

    @classmethod
    def of(cls, s: PopulationState) -> PopulationOut:
        return cls(
            counted_on=s.counted_on,
            municipalities=s.municipalities,
            residents=s.residents,
            loaded_at=s.loaded_at,
        )


def _population(request: Request) -> SqlPopulation:
    return request.app.state.population


def _refresh(request: Request) -> RefreshPopulation:
    return request.app.state.refresh_population


@population_router.get(
    "",
    response_model=PopulationOut,
    summary="The population numbers in use",
    responses=problem_responses((404, "Not Found", "the population is not loaded yet")),
)
async def get_population(
    population: Annotated[SqlPopulation, Depends(_population)],
) -> PopulationOut:
    if (state := await population.state()) is None:
        raise AppError(404, "Not Found", "the population is not loaded yet")
    return PopulationOut.of(state)


@population_router.post(
    "/refresh",
    response_model=PopulationOut,
    summary="Ask SURS for new numbers now",
    description="Happens by itself every `SURS_REFRESH_HOURS`. If it fails, the old numbers stay.",
    responses=problem_responses((502, "SURS Unavailable", "SURS does not answer: ConnectError")),
)
async def refresh_population(
    refresh: Annotated[RefreshPopulation, Depends(_refresh)],
) -> PopulationOut:
    try:
        return PopulationOut.of(await refresh())
    except (httpx.HTTPError, CircuitOpenError) as exc:
        detail = f"SURS does not answer: {type(exc).__name__}"
        raise AppError(502, "SURS Unavailable", detail) from exc
    except (IncompletePopulation, KeyError, ValueError) as exc:
        detail = f"SURS sent something unexpected: {type(exc).__name__}: {exc}"
        raise AppError(502, "SURS Unavailable", detail) from exc


# --------------------------------------------------------------------------- imports


class ImportOut(BaseModel):
    state: ImportState = Field(
        description="`failed`: see `error`; start it again", examples=["running"]
    )
    total: int = Field(description="Municipalities to read", examples=[212])
    done: int = Field(description="Municipalities read so far", examples=[61])
    new_recipients: int = Field(
        description="Organisations that were not known before", examples=[8210]
    )
    error: str | None = Field(description="Why the import failed", examples=[None])
    started_at: datetime = Field(description="Start, UTC", examples=["2026-12-24T12:00:00Z"])
    finished_at: datetime | None = Field(
        description="End, UTC; null while it runs", examples=[None]
    )

    @classmethod
    def of(cls, j: ImportJob) -> ImportOut:
        return cls(
            state=j.state,
            total=j.total,
            done=j.done,
            new_recipients=j.new_recipients,
            error=j.error,
            started_at=j.started_at,
            finished_at=j.finished_at,
        )


@imports_router.post(
    "",
    response_model=ImportOut,
    status_code=202,
    summary="Collect the recipients of older months",
    description="Reads all recipients from analytics-api in the background. Needed once, because "
    "NATS keeps events for 30 days. New months arrive as events.",
    responses=problem_responses((409, "Import Running", "an import is still running")),
)
async def start_import(job: Annotated[ImportRecipients, Depends(_import)]) -> ImportOut:
    try:
        return ImportOut.of(job.start())
    except ImportAlreadyRunning as exc:
        raise AppError(409, "Import Running", str(exc)) from exc


@imports_router.get(
    "/latest",
    response_model=ImportOut,
    summary="Progress of the last import since the service started",
    responses=problem_responses((404, "Not Found", "no import since the service started")),
)
async def latest_import(job: Annotated[ImportRecipients, Depends(_import)]) -> ImportOut:
    if job.job is None:
        raise AppError(404, "Not Found", "no import since the service started")
    return ImportOut.of(job.job)
