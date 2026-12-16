"""Domain: stored events and the projection logic that folds them into read-model state.

Projections are pure functions `apply(state, event) -> state`. The same function is used
for live updates (one event at a time) and for replay (all events from the start), so a
rebuilt read model is identical to the live one by construction.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from poraba_common.events import SourceFileReceived


@dataclass(frozen=True)
class StoredEvent:
    seq: int
    event_id: uuid.UUID
    stream_id: str
    version: int
    event_type: str
    schema_version: int
    payload: dict[str, Any]
    metadata: dict[str, Any]
    occurred_at: datetime


@dataclass(frozen=True)
class MonthStatus:
    obcina: str
    period: str
    stream_version: int
    files_received: int
    sha256: str
    blob_path: str
    row_count: int
    updated_at: datetime


def apply_month_status(state: MonthStatus | None, event: StoredEvent) -> MonthStatus | None:
    if event.event_type == SourceFileReceived.event_type:
        p = SourceFileReceived.model_validate(event.payload)
        if state is None:
            return MonthStatus(
                obcina=p.obcina,
                period=p.period,
                stream_version=event.version,
                files_received=1,
                sha256=p.sha256,
                blob_path=p.blob_path,
                row_count=p.row_count,
                updated_at=event.occurred_at,
            )
        return replace(
            state,
            stream_version=event.version,
            files_received=state.files_received + 1,
            sha256=p.sha256,
            blob_path=p.blob_path,
            row_count=p.row_count,
            updated_at=event.occurred_at,
        )
    return state  # events this projection doesn't care about


class ConcurrencyError(Exception):
    """Another writer appended to the stream first; the caller should retry."""
