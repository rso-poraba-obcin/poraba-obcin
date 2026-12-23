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
    obcina: str = Field(description="SURS municipality code", examples=["061"])
    period: str = Field(description="Month, YYYY-MM", examples=["2016-01"])
    stream_version: int = Field(description="Version of the last event applied", examples=[1])
    files_received: int = Field(description="Different files received so far", examples=[1])
    sha256: str = Field(
        description="Hash of the latest file",
        examples=["2b0e2b292b66073bcc0cb2849ec10895577d56e9bdc540128d2e6c490ae597bc"],
    )
    blob_path: str = Field(
        description="Where the latest file is archived",
        examples=["061/2016-01/2b0e2b292b66073b.xlsx"],
    )
    row_count: int = Field(description="Payments in the latest file", examples=[3933])
    updated_at: datetime = Field(
        description="Last change, UTC", examples=["2026-12-02T10:38:39.240775Z"]
    )


class EventOut(BaseModel):
    seq: int = Field(description="Position among all events", examples=[8144])
    event_id: uuid.UUID = Field(
        description="Unique id of the event", examples=["602b74e4-3cb9-4617-9dbc-20d93adff1ae"]
    )
    stream_id: str = Field(
        description="What the event is about: one municipality and month",
        examples=["obcina:061:2024-01"],
    )
    version: int = Field(description="Position in the stream", examples=[2])
    event_type: str = Field(
        description="Kind of event", examples=["processing.source_file.received"]
    )
    schema_version: int = Field(description="Version of the payload's format", examples=[1])
    payload: dict[str, Any] = Field(
        description="What happened; the fields depend on the event type",
        examples=[
            {
                "obcina": "061",
                "period": "2024-01",
                "sha256": "c33d65f3d4db5fb8fc006d2778b42756491c5abee1ea351e9fdbac14d8244db6",
                "blob_path": "061/2024-01/c33d65f3d4db5fb8.xlsx",
                "row_count": 3489,
            }
        ],
    )
    metadata: dict[str, Any] = Field(
        description="Who caused the event and in which request",
        examples=[
            {
                "producer": "processing",
                "tenant_id": None,
                "causation_id": "a67dc0b5-d717-4bdc-8b33-9bd9ef14035d",
                "correlation_id": "3f71eee1aec94540bff3f09c5b9438bf",
            }
        ],
    )
    occurred_at: datetime = Field(
        description="Time of the event, UTC", examples=["2026-12-22T13:18:33.173636Z"]
    )


class RebuildOut(BaseModel):
    events_replayed: int = Field(description="Events read", examples=[8153])
    rows_written: int = Field(description="Rows of the rebuilt read model", examples=[2546])


@queries.get(
    "/months",
    response_model=list[MonthStatusOut],
    summary="Processed municipality-months (read model)",
)
async def list_months(
    store: Store,
    obcina: Annotated[
        str | None,
        Query(pattern=r"^\d{3}$", description="Only this municipality (SURS)", examples=["061"]),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=5000, description="Most rows to return")] = 100,
) -> list[MonthStatusOut]:
    return [MonthStatusOut(**vars(m)) for m in await store.month_status(obcina, limit)]


@queries.get(
    "/streams/{stream_id}/events",
    response_model=list[EventOut],
    summary="All events of one stream (write model, audit trail)",
    responses=problem_responses((404, "Not Found", "stream obcina:061:2024-01 has no events")),
)
async def stream_events(
    store: Store,
    stream_id: Annotated[
        str,
        Path(
            description="`obcina:<SURS code>:<YYYY-MM>`",
            examples=["obcina:061:2024-01"],
        ),
    ],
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
    obcina: str = Field(description="SURS municipality code", examples=["061"])
    period: str = Field(description="Month, YYYY-MM", examples=["2016-01"])
    line_no: int = Field(description="Row number in the UJP file", examples=[1])
    paid_on: date = Field(description="Day of the payment", examples=["2016-01-04"])
    amount: Decimal = Field(
        description="Amount as text, so that no cent is lost to rounding", examples=["6685.83"]
    )
    currency: str = Field(description="Currency code", examples=["EUR"])
    account: str = Field(
        description="Recipient account ('Fizična oseba' for individuals)",
        examples=["Fizična oseba"],
    )
    recipient: str = Field(
        description="Recipient; UJP hides the names of individuals", examples=["FIZIČNA OSEBA"]
    )
    address: str = Field(description="Address of the recipient", examples=["FIZIČNA OSEBA"])
    purpose: str = Field(
        description="Payment purpose (NAMEN) as given by UJP", examples=["DRUGI NAMENI PLAČILA"]
    )
    category: Category = Field(
        description="Our classification; `own` are transfers to the municipality's own accounts",
        examples=["spending"],
    )


class PaymentPage(BaseModel):
    total: int = Field(description="Matching payments in total", examples=[3933])
    limit: int = Field(description="Page size used", examples=[100])
    offset: int = Field(description="Payments skipped before this page", examples=[0])
    items: list[PaymentOut] = Field(description="Payments of this page")


@queries.get(
    "/payments",
    response_model=PaymentPage,
    summary="Individual payments of a municipality (read model)",
    description="Every payment of the latest UJP file, with its category "
    "(`spending`, `salary`, `tax`, `own`). Ordered by date, or largest first with `sort=amount`.",
)
async def list_payments(
    payments: Annotated[SqlPayments, Depends(_payments)],
    obcina: Annotated[
        str, Query(pattern=r"^\d{3}$", description="SURS municipality code", examples=["061"])
    ],
    period: Annotated[
        str | None,
        Query(pattern=r"^\d{4}-\d{2}$", description="Only this month", examples=["2016-01"]),
    ] = None,
    category: Annotated[Category | None, Query(description="Only this category")] = None,
    sort: Annotated[
        Literal["date", "amount"], Query(description="By date, or largest first")
    ] = "date",
    limit: Annotated[int, Query(ge=1, le=1000, description="Page size")] = 100,
    offset: Annotated[int, Query(ge=0, description="Payments to skip")] = 0,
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
    obcina: str | None = Field(
        None, pattern=r"^\d{3}$", description="SURS code; omitted = all municipalities"
    )


class ReprocessOut(BaseModel):
    id: int = Field(description="Number of the job since the service started", examples=[1])
    state: JobState = Field(description="State of the job", examples=["running"])
    period_prefix: str | None = Field(description="Year or month asked for", examples=["2016"])
    obcina: str | None = Field(description="Municipality asked for, null = all", examples=[None])
    total: int = Field(description="Municipality-months in the job", examples=[2544])
    done: int = Field(description="Processed so far, including failed", examples=[1200])
    failed: int = Field(description="Months that could not be processed", examples=[1])
    errors: list[dict[str, str]] = Field(
        description="The first 100 failures with the reason",
        examples=[
            [
                {
                    "obcina": "061",
                    "period": "2016-03",
                    "error": "PermanentError: 061/2016-03/c33d65f3d4db5fb8.xlsx: "
                    "BadZipFile: File is not a zip file",
                }
            ]
        ],
    )
    started_at: datetime = Field(
        description="Start of the job, UTC", examples=["2026-12-22T14:00:00Z"]
    )
    finished_at: datetime | None = Field(
        description="End of the job, UTC; null while it runs", examples=[None]
    )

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
    responses=problem_responses((409, "Reprocess Running", "reprocess 1 is still running")),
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
    responses=problem_responses((404, "Not Found", "reprocess 1 does not exist")),
)
async def get_reprocess(
    job_id: Annotated[int, Path(description="Number of the job", examples=[1])],
    reprocess: Annotated[Reprocess, Depends(_reprocess)],
) -> ReprocessOut:
    if (job := reprocess.get(job_id)) is None:
        raise AppError(404, "Not Found", f"reprocess {job_id} does not exist")
    return ReprocessOut.of(job)
