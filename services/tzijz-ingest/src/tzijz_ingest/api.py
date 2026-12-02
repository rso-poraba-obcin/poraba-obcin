from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from poraba_common.api import API_PREFIX, AppError, problem_responses
from poraba_common.resilience import CircuitOpenError
from tzijz_ingest.application import (
    Backfill,
    BackfillAlreadyRunning,
    BackfillJob,
    BackfillState,
    FetchMonth,
)
from tzijz_ingest.domain import Fetch, FetchStatus, MonthKey
from tzijz_ingest.municipalities import Municipalities
from tzijz_ingest.ports import FetchRepository

router = APIRouter(prefix=f"{API_PREFIX}/fetches", tags=["fetches"])
backfills = APIRouter(prefix=f"{API_PREFIX}/backfills", tags=["backfills"])
municipalities_router = APIRouter(prefix=f"{API_PREFIX}/municipalities", tags=["municipalities"])

_PERIOD = r"^\d{4}-(0[1-9]|1[0-2])$"


class FetchRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"obcina": "061", "period": "2024-01"}]}
    )

    obcina: str = Field(pattern=r"^\d{3}$", description="SURS municipality code", examples=["061"])
    period: str = Field(
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Month, YYYY-MM", examples=["2024-01"]
    )


class FetchOut(BaseModel):
    id: int
    obcina: str
    period: str
    status: FetchStatus
    source_url: str
    sha256: str | None
    size_bytes: int | None
    blob_path: str | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, f: Fetch) -> FetchOut:
        return cls(
            id=f.id or 0,
            obcina=f.key.obcina,
            period=f.key.period,
            status=f.status,
            source_url=f.source_url,
            sha256=f.sha256,
            size_bytes=f.size_bytes,
            blob_path=f.blob_path,
            error=f.error,
            started_at=f.started_at,
            finished_at=f.finished_at,
        )


def _use_case(request: Request) -> FetchMonth:
    return request.app.state.fetch_month


def _repo(request: Request) -> FetchRepository:
    return request.app.state.fetch_repo


def _municipalities(request: Request) -> Municipalities:
    return request.app.state.municipalities


def _backfill(request: Request) -> Backfill:
    return request.app.state.backfill


@router.post(
    "",
    response_model=FetchOut,
    summary="Fetch one municipality-month from UJP",
    description=(
        "Downloads the XLSX for (obcina, period). If its hash differs from the last published "
        "file, the file is archived in blob storage and `tzijz.month.fetched` is published. "
        "Resulting status: `published`, `unchanged` or `not_found`."
    ),
    responses=problem_responses(422, 502, 503),
)
async def create_fetch(
    body: FetchRequest,
    fetch_month: Annotated[FetchMonth, Depends(_use_case)],
    municipalities: Annotated[Municipalities, Depends(_municipalities)],
) -> FetchOut:
    if body.obcina not in municipalities:
        raise AppError(422, "Unknown Municipality", f"no municipality with SURS code {body.obcina}")
    try:
        return FetchOut.of(await fetch_month(MonthKey(body.obcina, body.period)))
    except CircuitOpenError as exc:
        raise AppError(503, "UJP Unavailable", f"{exc}; retry later") from exc
    except Exception as exc:
        raise AppError(502, "UJP Download Failed", f"{type(exc).__name__}: {exc}") from exc


@router.get("", response_model=list[FetchOut], summary="List fetches, newest first")
async def list_fetches(
    repo: Annotated[FetchRepository, Depends(_repo)],
    obcina: Annotated[str | None, Query(pattern=r"^\d{3}$", examples=["061"])] = None,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$", examples=["2024-01"])] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[FetchOut]:
    return [FetchOut.of(f) for f in await repo.list(obcina, period, limit)]


@router.get(
    "/{fetch_id}",
    response_model=FetchOut,
    summary="Get one fetch",
    responses=problem_responses(404),
)
async def get_fetch(fetch_id: int, repo: Annotated[FetchRepository, Depends(_repo)]) -> FetchOut:
    fetch = await repo.get(fetch_id)
    if fetch is None:
        raise AppError(404, "Not Found", f"fetch {fetch_id} does not exist")
    return FetchOut.of(fetch)


# --------------------------------------------------------------------------- backfills


class BackfillRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"period_from": "2016-01", "period_to": "2016-12"}]}
    )

    period_from: str = Field(pattern=_PERIOD, description="First month, YYYY-MM")
    period_to: str = Field(pattern=_PERIOD, description="Last month (inclusive), YYYY-MM")
    obcine: list[str] | None = Field(
        None,
        description="SURS codes to fetch; omitted = all 212 municipalities",
        examples=[["061"]],
    )
    skip_published: bool = Field(
        True, description="Skip months already published (resume). False = re-check everything."
    )


class BackfillOut(BaseModel):
    id: int
    state: BackfillState
    period_from: str
    period_to: str
    municipalities: int
    skip_published: bool
    total: int = Field(description="Municipality-months in the job")
    done: int = Field(description="Processed so far, including skipped")
    progress: float = Field(description="done / total, 0..1")
    counts: dict[str, int] = Field(description="Results by fetch status, plus `skipped`")
    current: str | None = Field(description="Month being fetched, `obcina/period`")
    failures: list[dict[str, str]]
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    eta_seconds: float | None = Field(description="Rough remaining time at the current pace")

    @classmethod
    def of(cls, j: BackfillJob) -> BackfillOut:
        eta = None
        if j.state is BackfillState.RUNNING and j.done:
            elapsed = (datetime.now(j.started_at.tzinfo) - j.started_at).total_seconds()
            eta = round(elapsed / j.done * (j.total - j.done))
        return cls(
            id=j.id,
            state=j.state,
            period_from=j.period_from,
            period_to=j.period_to,
            municipalities=len(j.obcine),
            skip_published=j.skip_published,
            total=j.total,
            done=j.done,
            progress=round(j.done / j.total, 4) if j.total else 1.0,
            counts=dict(j.counts),
            current=j.current,
            failures=j.failures,
            error=j.error,
            started_at=j.started_at,
            finished_at=j.finished_at,
            eta_seconds=eta,
        )


@backfills.post(
    "",
    response_model=BackfillOut,
    status_code=202,
    summary="Start a historical ingest",
    description=(
        "Fetches every (municipality, month) in the range in the background, month by month, "
        "respecting the UJP rate limit. Already published months are skipped, so starting the "
        "same backfill again resumes it. Only one backfill runs at a time."
    ),
    responses=problem_responses(409, 422),
)
async def start_backfill(
    body: BackfillRequest,
    backfill: Annotated[Backfill, Depends(_backfill)],
    municipalities: Annotated[Municipalities, Depends(_municipalities)],
) -> BackfillOut:
    if body.period_from > body.period_to:
        raise AppError(422, "Invalid Range", "period_from must not be after period_to")
    codes = body.obcine or municipalities.codes()
    if unknown := sorted(set(codes) - set(municipalities.codes())):
        raise AppError(422, "Unknown Municipality", f"unknown SURS codes: {', '.join(unknown)}")
    try:
        job = backfill.start(body.period_from, body.period_to, codes, body.skip_published)
    except BackfillAlreadyRunning as exc:
        raise AppError(409, "Backfill Running", str(exc)) from exc
    return BackfillOut.of(job)


@backfills.get("", response_model=list[BackfillOut], summary="List backfills since start")
async def list_backfills(backfill: Annotated[Backfill, Depends(_backfill)]) -> list[BackfillOut]:
    return [BackfillOut.of(j) for j in backfill.list()]


@backfills.get(
    "/{job_id}",
    response_model=BackfillOut,
    summary="Backfill progress",
    responses=problem_responses(404),
)
async def get_backfill(
    job_id: int, backfill: Annotated[Backfill, Depends(_backfill)]
) -> BackfillOut:
    if (job := backfill.get(job_id)) is None:
        raise AppError(404, "Not Found", f"backfill {job_id} does not exist")
    return BackfillOut.of(job)


@backfills.delete(
    "/{job_id}",
    response_model=BackfillOut,
    summary="Stop a backfill",
    responses=problem_responses(404),
)
async def cancel_backfill(
    job_id: int, backfill: Annotated[Backfill, Depends(_backfill)]
) -> BackfillOut:
    if (job := await backfill.cancel(job_id)) is None:
        raise AppError(404, "Not Found", f"backfill {job_id} does not exist")
    return BackfillOut.of(job)


# --------------------------------------------------------------------------- municipalities


class MunicipalityOut(BaseModel):
    sifra: str = Field(description="SURS code", examples=["061"])
    naziv: str = Field(examples=["Ljubljana"])
    davcna: str = Field(description="Tax number used by UJP", examples=["67593321"])


@municipalities_router.get(
    "", response_model=list[MunicipalityOut], summary="Municipalities and their UJP tax numbers"
)
async def list_municipalities(
    municipalities: Annotated[Municipalities, Depends(_municipalities)],
) -> list[MunicipalityOut]:
    return [
        MunicipalityOut(sifra=m.sifra, naziv=m.naziv, davcna=m.davcna) for m in municipalities.all()
    ]
