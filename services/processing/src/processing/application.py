from __future__ import annotations

import asyncio
from typing import Protocol

from poraba_common.events import Envelope, MonthFetched, SourceFileReceived, new_envelope
from poraba_common.logs import get_logger
from processing.domain import StoredEvent
from processing.parsing import count_data_rows

log = get_logger(__name__)


class RawReader(Protocol):
    async def get(self, path: str) -> bytes: ...


class EventStore(Protocol):
    async def has_caused(self, causation_id, event_type: str) -> bool: ...
    async def append(self, envelope: Envelope) -> StoredEvent: ...


class HandleMonthFetched:
    """tzijz.month.fetched -> read the raw file (claim check) -> record SourceFileReceived.

    Idempotent: JetStream delivers at-least-once, so a redelivered event that was already
    handled is detected via its causation id and skipped.
    """

    def __init__(self, raw: RawReader, store: EventStore, producer: str) -> None:
        self.raw, self.store, self.producer = raw, store, producer

    async def __call__(self, incoming: Envelope[MonthFetched]) -> StoredEvent | None:
        if await self.store.has_caused(incoming.event_id, SourceFileReceived.event_type):
            log.info("event.duplicate_skipped", event_id=str(incoming.event_id))
            return None
        p = incoming.payload
        data = await self.raw.get(p.blob_path)
        rows = await asyncio.to_thread(count_data_rows, data)
        event = new_envelope(
            SourceFileReceived(
                obcina=p.obcina,
                period=p.period,
                blob_path=p.blob_path,
                sha256=p.sha256,
                row_count=rows,
            ),
            producer=self.producer,
            stream_id=incoming.stream_id,
            caused_by=incoming,
        )
        stored = await self.store.append(event)
        log.info(
            "source_file.recorded", stream_id=stored.stream_id, version=stored.version, rows=rows
        )
        return stored
