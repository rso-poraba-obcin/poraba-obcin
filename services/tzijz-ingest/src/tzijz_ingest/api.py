from __future__ import annotations

from datetime import datetime
from typing import Annotated

import nats.errors
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from poraba_common.api import API_PREFIX, AppError, problem_responses
from poraba_common.reference import Municipalities
from poraba_common.resilience import CircuitOpenError
from tzijz_ingest.application import (
    Backfill,
    BackfillAlreadyRunning,
    BackfillJob,
    BackfillState,
    DownloadsPaused,
    FetchMonth,
)
from tzijz_ingest.domain import Fetch, FetchStatus, MonthKey
from tzijz_ingest.ports import FetchRepository

router = APIRouter(prefix=f"{API_PREFIX}/fetches", tags=["fetches"])
backfills = APIRouter(prefix=f"{API_PREFIX}/backfills", tags=["backfills"])
municipalities_router = APIRouter(prefix=f"{API_PREFIX}/municipalities", tags=["municipalities"])

_PERIOD = r"^\d{4}-(0[1-9]|1[0-2])$"
_BackfillId = Annotated[int, Path(description="Number of the backfill", examples=[2])]
_BACKFILL_NOT_FOUND = (404, "Not Found", "backfill 2 does not exist")


class FetchRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"obcina": "061", "period": "2024-01"}]}
    )

    obcina: str = Field(pattern=r"^\d{3}$", description="SURS municipality code", examples=["061"])
    period: str = Field(
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Month, YYYY-MM", examples=["2024-01"]
    )


class FetchOut(BaseModel):
    id: int = Field(description="Number of the download", examples=[2551])
    obcina: str = Field(description="SURS municipality code", examples=["061"])
    period: str = Field(description="Month, YYYY-MM", examples=["2024-01"])
    status: FetchStatus = Field(
        description="`published`: new or changed file, processing was notified. `unchanged`: same "
        "content as before. `not_found`: UJP has no file. `failed`: see `error`. `running` and "
        "`stored` are intermediate.",
        examples=["published"],
    )
    source_url: str = Field(
        description="Address the file was downloaded from",
        examples=[
            "https://storitve.ujp.gov.si/RPU/zdijz/Excel.aspx"
            "?DatumOd=01.01.2024&DatumDo=31.01.2024&Davcna=67593321"
        ],
    )
    sha256: str | None = Field(
        description="Hash of the file's content; decides whether the file changed",
        examples=["c33d65f3d4db5fb8fc006d2778b42756491c5abee1ea351e9fdbac14d8244db6"],
    )
    size_bytes: int | None = Field(description="Size of the file", examples=[153004])
    blob_path: str | None = Field(
        description="Where the file is archived", examples=["061/2024-01/c33d65f3d4db5fb8.xlsx"]
    )
    error: str | None = Field(description="Reason, if the download failed", examples=[None])
    started_at: datetime = Field(
        description="Start of the download, UTC", examples=["2026-12-22T13:18:30.350000Z"]
    )
    finished_at: datetime | None = Field(
        description="End of the download, UTC", examples=["2026-12-22T13:18:31.420000Z"]
    )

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
    responses=problem_responses(
        (422, "Unknown Municipality", "no municipality with SURS code 999"),
        (502, "UJP Download Failed", "ConnectError: [Errno -2] Name or service not known"),
        (503, "UJP Unavailable", "circuit 'ujp' is open; retry later"),
        (503, "Downloads Paused", "UJP downloads are switched off (ujp_downloads_enabled)"),
    ),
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
    except DownloadsPaused as exc:
        raise AppError(503, "Downloads Paused", str(exc)) from exc
    except CircuitOpenError as exc:
        raise AppError(503, "UJP Unavailable", f"{exc}; retry later") from exc
    except Exception as exc:
        raise AppError(502, "UJP Download Failed", f"{type(exc).__name__}: {exc}") from exc


@router.post(
    "/resend",
    response_model=FetchOut,
    summary="Process the latest file of a month again",
    description="Publishes `tzijz.month.fetched` again for the file that is already archived. "
    "For a month that processing rejected, e.g. after its parser was fixed. UJP is not contacted.",
    responses=problem_responses(
        (404, "Not Found", "no file of 061 for 2024-01 has been published yet"),
        (503, "Events Unavailable", "the event was not sent: TimeoutError: nats: timeout"),
    ),
)
async def resend(
    body: FetchRequest, fetch_month: Annotated[FetchMonth, Depends(_use_case)]
) -> FetchOut:
    try:
        fetch = await fetch_month.resend(MonthKey(body.obcina, body.period))
    except (ConnectionError, nats.errors.Error) as exc:
        detail = f"the event was not sent: {type(exc).__name__}: {exc}"
        raise AppError(503, "Events Unavailable", detail) from exc
    if fetch is None:
        detail = f"no file of {body.obcina} for {body.period} has been published yet"
        raise AppError(404, "Not Found", detail)
    return FetchOut.of(fetch)


@router.get("", response_model=list[FetchOut], summary="List fetches, newest first")
async def list_fetches(
    repo: Annotated[FetchRepository, Depends(_repo)],
    obcina: Annotated[
        str | None,
        Query(pattern=r"^\d{3}$", description="Only this municipality (SURS)", examples=["061"]),
    ] = None,
    period: Annotated[
        str | None,
        Query(pattern=r"^\d{4}-\d{2}$", description="Only this month", examples=["2024-01"]),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500, description="Most rows to return")] = 50,
) -> list[FetchOut]:
    return [FetchOut.of(f) for f in await repo.list(obcina, period, limit)]


@router.get(
    "/{fetch_id}",
    response_model=FetchOut,
    summary="Get one fetch",
    responses=problem_responses((404, "Not Found", "fetch 42 does not exist")),
)
async def get_fetch(
    fetch_id: Annotated[int, Path(description="Number of the download", examples=[42])],
    repo: Annotated[FetchRepository, Depends(_repo)],
) -> FetchOut:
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
    id: int = Field(description="Number of the backfill since the service started", examples=[2])
    state: BackfillState = Field(
        description="`failed` means aborted, e.g. UJP was unavailable for too long",
        examples=["running"],
    )
    paused: bool = Field(
        description="Running, but waiting because downloads are switched off", examples=[False]
    )
    period_from: str = Field(description="First month", examples=["2017-01"])
    period_to: str = Field(description="Last month (inclusive)", examples=["2026-11"])
    municipalities: int = Field(description="Number of municipalities", examples=[212])
    skip_published: bool = Field(description="Skips months already published", examples=[True])
    total: int = Field(description="Municipality-months in the job", examples=[25228])
    done: int = Field(description="Processed so far, including skipped", examples=[4026])
    progress: float = Field(description="done / total, 0..1", examples=[0.1596])
    counts: dict[str, int] = Field(
        description="Results by fetch status, plus `skipped`",
        examples=[{"published": 4020, "not_found": 5, "failed": 1}],
    )
    current: str | None = Field(
        description="Month being fetched, `obcina/period`", examples=["212/2018-07"]
    )
    failures: list[dict[str, str]] = Field(
        description="The first 200 failed months with the reason",
        examples=[[{"obcina": "061", "period": "2018-03", "error": "ReadTimeout: "}]],
    )
    error: str | None = Field(description="Why the whole job was aborted", examples=[None])
    started_at: datetime = Field(
        description="Start of the job, UTC", examples=["2026-12-22T13:18:50.819802Z"]
    )
    finished_at: datetime | None = Field(
        description="End of the job, UTC; null while it runs", examples=[None]
    )
    eta_seconds: float | None = Field(
        description="Rough remaining time at the current pace", examples=[23439]
    )

    @classmethod
    def of(cls, j: BackfillJob) -> BackfillOut:
        eta = None
        if j.state is BackfillState.RUNNING and j.done:
            elapsed = (datetime.now(j.started_at.tzinfo) - j.started_at).total_seconds()
            eta = round(elapsed / j.done * (j.total - j.done))
        return cls(
            id=j.id,
            state=j.state,
            paused=j.paused,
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
    responses=problem_responses(
        (409, "Backfill Running", "backfill 2 is still running"),
        (422, "Invalid Range", "period_from must not be after period_to"),
        (422, "Unknown Municipality", "unknown SURS codes: 998, 999"),
    ),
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
    responses=problem_responses(_BACKFILL_NOT_FOUND),
)
async def get_backfill(
    job_id: _BackfillId, backfill: Annotated[Backfill, Depends(_backfill)]
) -> BackfillOut:
    if (job := backfill.get(job_id)) is None:
        raise AppError(404, "Not Found", f"backfill {job_id} does not exist")
    return BackfillOut.of(job)


@backfills.delete(
    "/{job_id}",
    response_model=BackfillOut,
    summary="Stop a backfill",
    responses=problem_responses(_BACKFILL_NOT_FOUND),
)
async def cancel_backfill(
    job_id: _BackfillId, backfill: Annotated[Backfill, Depends(_backfill)]
) -> BackfillOut:
    if (job := await backfill.cancel(job_id)) is None:
        raise AppError(404, "Not Found", f"backfill {job_id} does not exist")
    return BackfillOut.of(job)


# --------------------------------------------------------------------------- municipalities


class MunicipalityOut(BaseModel):
    sifra: str = Field(description="SURS code", examples=["061"])
    naziv: str = Field(description="Name", examples=["Ljubljana"])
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
