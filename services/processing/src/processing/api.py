from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from poraba_common.api import API_PREFIX, AppError, problem_responses
from poraba_common.events import Category
from processing.adapters.eventstore import SqlEventStore
from processing.adapters.payments import SqlPayments
from processing.application import JobState, Reprocess, ReprocessAlreadyRunning, ReprocessJob

queries = APIRouter(prefix=API_PREFIX, tags=["read model"])
admin = APIRouter(prefix=f"{API_PREFIX}/admin", tags=["admin"])


def _store(request: Request) -> SqlEventStore:
    return request.app.state.event_store


Store = Annotated[SqlEventStore, Depends(_store)]


class MonthStatusOut(BaseModel):
    obcina: str
    period: str
    stream_version: int
    files_received: int
    sha256: str
    blob_path: str
    row_count: int
    updated_at: datetime


class EventOut(BaseModel):
    seq: int
    event_id: uuid.UUID
    stream_id: str
    version: int
    event_type: str
    schema_version: int
    payload: dict[str, Any]
    metadata: dict[str, Any]
    occurred_at: datetime


class RebuildOut(BaseModel):
    events_replayed: int
    rows_written: int


@queries.get(
    "/months",
    response_model=list[MonthStatusOut],
    summary="Processed municipality-months (read model)",
)
async def list_months(
    store: Store,
    obcina: Annotated[str | None, Query(pattern=r"^\d{3}$", examples=["061"])] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 100,
) -> list[MonthStatusOut]:
    return [MonthStatusOut(**vars(m)) for m in await store.month_status(obcina, limit)]


@queries.get(
    "/streams/{stream_id}/events",
    response_model=list[EventOut],
    summary="All events of one stream (write model, audit trail)",
    responses=problem_responses(404),
)
async def stream_events(
    store: Store,
    stream_id: Annotated[str, Path(examples=["obcina:061:2024-01"])],
) -> list[EventOut]:
    events = await store.stream(stream_id)
    if not events:
        raise AppError(404, "Not Found", f"stream {stream_id} has no events")
    return [EventOut(**vars(e)) for e in events]


@admin.post(
    "/projections/month-status/rebuild",
    response_model=RebuildOut,
    summary="Rebuild the month_status read model by replaying all events",
)
async def rebuild(store: Store) -> RebuildOut:
    replayed, rows = await store.rebuild_month_status()
    return RebuildOut(events_replayed=replayed, rows_written=rows)


# --------------------------------------------------------------------------- payments


def _payments(request: Request) -> SqlPayments:
    return request.app.state.payments


def _reprocess(request: Request) -> Reprocess:
    return request.app.state.reprocess


class PaymentOut(BaseModel):
    obcina: str
    period: str
    line_no: int = Field(description="Row number in the UJP file")
    paid_on: date
    amount: Decimal
    currency: str
    account: str = Field(description="Recipient account ('Fizična oseba' for individuals)")
    recipient: str
    address: str
    purpose: str = Field(description="Payment purpose (NAMEN) as given by UJP")
    category: Category


class PaymentPage(BaseModel):
    total: int = Field(description="Matching payments in total")
    limit: int
    offset: int
    items: list[PaymentOut]


@queries.get(
    "/payments",
    response_model=PaymentPage,
    summary="Individual payments of a municipality (read model)",
    description="Every payment of the latest UJP file, with its category "
    "(`spending`, `salary`, `tax`, `own`). Ordered by date, or largest first with `sort=amount`.",
)
async def list_payments(
    payments: Annotated[SqlPayments, Depends(_payments)],
    obcina: Annotated[str, Query(pattern=r"^\d{3}$", examples=["061"])],
    period: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$", examples=["2016-01"])] = None,
    category: Category | None = None,
    sort: Literal["date", "amount"] = "date",
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaymentPage:
    total, rows = await payments.list(
        obcina, period, category, limit, offset, largest_first=sort == "amount"
    )
    return PaymentPage(
        total=total,
        limit=limit,
        offset=offset,
        items=[PaymentOut(**{f: getattr(r, f) for f in PaymentOut.model_fields}) for r in rows],
    )


# --------------------------------------------------------------------------- reprocess


class ReprocessRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"period_prefix": "2016"}]})

    period_prefix: str | None = Field(
        None, pattern=r"^\d{4}(-\d{2})?$", description="'2016' or '2016-03'; omitted = all"
    )
    obcina: str | None = Field(None, pattern=r"^\d{3}$")


class ReprocessOut(BaseModel):
    id: int
    state: JobState
    period_prefix: str | None
    obcina: str | None
    total: int
    done: int
    failed: int
    errors: list[dict[str, str]]
    started_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, j: ReprocessJob) -> ReprocessOut:
        return cls(**{f: getattr(j, f) for f in cls.model_fields})


@admin.post(
    "/reprocess",
    response_model=ReprocessOut,
    status_code=202,
    summary="Re-parse received files with the current rules",
    description="Background job: re-reads the latest raw file of every matching "
    "municipality-month from blob storage, replaces its payments and publishes "
    "`transactions.month.replaced` again (so analytics is rebuilt). UJP is not contacted.",
    responses=problem_responses(409),
)
async def start_reprocess(
    body: ReprocessRequest, reprocess: Annotated[Reprocess, Depends(_reprocess)]
) -> ReprocessOut:
    try:
        return ReprocessOut.of(reprocess.start(body.period_prefix, body.obcina))
    except ReprocessAlreadyRunning as exc:
        raise AppError(409, "Reprocess Running", str(exc)) from exc


@admin.get("/reprocess", response_model=list[ReprocessOut], summary="Reprocess jobs since start")
async def list_reprocess(
    reprocess: Annotated[Reprocess, Depends(_reprocess)],
) -> list[ReprocessOut]:
    return [ReprocessOut.of(j) for j in reprocess.list()]


@admin.get(
    "/reprocess/{job_id}",
    response_model=ReprocessOut,
    summary="Reprocess progress",
    responses=problem_responses(404),
)
async def get_reprocess(
    job_id: int, reprocess: Annotated[Reprocess, Depends(_reprocess)]
) -> ReprocessOut:
    if (job := reprocess.get(job_id)) is None:
        raise AppError(404, "Not Found", f"reprocess {job_id} does not exist")
    return ReprocessOut.of(job)
