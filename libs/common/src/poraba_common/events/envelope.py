from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from poraba_common import context


class EventPayload(BaseModel):
    """Base class for event payloads. Subclasses set event_type and schema_version."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    event_type: ClassVar[str]
    schema_version: ClassVar[int] = 1


class Envelope[P: EventPayload](BaseModel):
    """Metadata wrapper around every event.

    - event_id: unique; also sent as the NATS `Nats-Msg-Id` header for broker-side dedup.
    - stream_id: the aggregate the event belongs to, e.g. `obcina:061:2024-03`.
    - correlation_id: shared by all events/requests in one flow.
    - causation_id: event_id of the event that caused this one (None for the first).
    - tenant_id: None for shared public data.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    event_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    event_type: str
    schema_version: int
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    producer: str
    stream_id: str
    correlation_id: str
    causation_id: uuid.UUID | None = None
    tenant_id: str | None = None
    payload: P

    @property
    def subject(self) -> str:
        return self.event_type


def new_envelope[P: EventPayload](
    payload: P,
    *,
    producer: str,
    stream_id: str,
    caused_by: Envelope | None = None,
) -> Envelope[P]:
    """Build an envelope; correlation/tenant come from the causing event or the current context."""
    return Envelope[type(payload)](
        event_type=payload.event_type,
        schema_version=payload.schema_version,
        producer=producer,
        stream_id=stream_id,
        correlation_id=caused_by.correlation_id if caused_by else context.correlation_id(),
        causation_id=caused_by.event_id if caused_by else None,
        tenant_id=caused_by.tenant_id if caused_by else context.tenant_id(),
        payload=payload,
    )
