from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel

from poraba_common.api import API_PREFIX, AppError, problem_responses
from processing.adapters.eventstore import SqlEventStore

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
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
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
