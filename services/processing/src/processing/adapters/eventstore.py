"""Postgres event store with synchronous projection (requirement 12).

append(): in ONE transaction
  1. read the stream's current version
  2. insert the event as version + 1   (unique (stream_id, version) -> optimistic concurrency)
  3. fold the event into the month_status read model
rebuild(): wipe the read model and replay every event in `seq` order through the same
projection function.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from poraba_common.db import Database
from poraba_common.events import Envelope
from processing.adapters.tables import EventRow, MonthStatusRow
from processing.domain import ConcurrencyError, MonthStatus, StoredEvent, apply_month_status

_STATUS_FIELDS = (
    "obcina",
    "period",
    "stream_version",
    "files_received",
    "sha256",
    "blob_path",
    "row_count",
    "updated_at",
)


def _stored(row: EventRow) -> StoredEvent:
    return StoredEvent(
        seq=row.seq,
        event_id=row.event_id,
        stream_id=row.stream_id,
        version=row.version,
        event_type=row.event_type,
        schema_version=row.schema_version,
        payload=row.payload,
        metadata=row.metadata_,
        occurred_at=row.occurred_at,
    )


def _status(row: MonthStatusRow | None) -> MonthStatus | None:
    return MonthStatus(**{f: getattr(row, f) for f in _STATUS_FIELDS}) if row else None


class SqlEventStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def has_caused(self, causation_id, event_type: str) -> bool:
        q = select(EventRow.seq).where(
            EventRow.causation_id == causation_id, EventRow.event_type == event_type
        )
        async with self.db.session() as s:
            return (await s.execute(q.limit(1))).first() is not None

    async def append(self, envelope: Envelope) -> StoredEvent:
        return (await self.append_many([envelope]))[0]

    async def append_many(
        self,
        envelopes: list[Envelope],
        also: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> list[StoredEvent]:
        """Append events to their stream and run `also` (e.g. a read-model block replace)
        in the same transaction: either everything is stored or nothing is."""
        stored: list[StoredEvent] = []
        try:
            async with self.db.session() as s, s.begin():
                for envelope in envelopes:
                    current = await s.scalar(
                        select(func.coalesce(func.max(EventRow.version), 0)).where(
                            EventRow.stream_id == envelope.stream_id
                        )
                    )
                    row = EventRow(
                        event_id=envelope.event_id,
                        stream_id=envelope.stream_id,
                        version=current + 1,
                        event_type=envelope.event_type,
                        schema_version=envelope.schema_version,
                        payload=envelope.payload.model_dump(mode="json"),
                        metadata_=envelope.model_dump(
                            mode="json",
                            include={"producer", "correlation_id", "causation_id", "tenant_id"},
                        ),
                        causation_id=envelope.causation_id,
                        occurred_at=envelope.occurred_at,
                    )
                    s.add(row)
                    await s.flush()
                    event = _stored(row)
                    await self._project(s, event)
                    stored.append(event)
                if also is not None:
                    await also(s)
            return stored
        except IntegrityError as exc:
            raise ConcurrencyError(str(exc.orig)) from exc

    async def find_caused(self, causation_id, event_type: str) -> StoredEvent | None:
        q = select(EventRow).where(
            EventRow.causation_id == causation_id, EventRow.event_type == event_type
        )
        async with self.db.session() as s:
            row = (await s.execute(q.limit(1))).scalar_one_or_none()
        return _stored(row) if row else None

    async def latest_sources(
        self, period_prefix: str | None = None, obcina: str | None = None
    ) -> list[MonthStatus]:
        """Latest raw file of every municipality-month (input for reprocessing)."""
        q = select(MonthStatusRow).order_by(MonthStatusRow.period, MonthStatusRow.obcina)
        if period_prefix:
            q = q.where(MonthStatusRow.period.startswith(period_prefix))
        if obcina:
            q = q.where(MonthStatusRow.obcina == obcina)
        async with self.db.session() as s:
            return [_status(r) for r in (await s.execute(q)).scalars()]

    async def _project(self, s: AsyncSession, event: StoredEvent) -> None:
        p = event.payload
        if "obcina" not in p or "period" not in p:
            return
        current = _status(await s.get(MonthStatusRow, (p["obcina"], p["period"])))
        new = apply_month_status(current, event)
        if new is not None and new != current:
            values = {f: getattr(new, f) for f in _STATUS_FIELDS}
            stmt = insert(MonthStatusRow).values(**values)
            await s.execute(
                stmt.on_conflict_do_update(index_elements=["obcina", "period"], set_=values)
            )

    async def stream(self, stream_id: str) -> list[StoredEvent]:
        q = select(EventRow).where(EventRow.stream_id == stream_id).order_by(EventRow.version)
        async with self.db.session() as s:
            return [_stored(r) for r in (await s.execute(q)).scalars()]

    async def rebuild_month_status(self) -> tuple[int, int]:
        """Replay all events into a fresh read model. Returns (events_replayed, rows_written)."""
        state: dict[tuple[str, str], MonthStatus] = {}
        replayed = 0
        async with self.db.session() as s, s.begin():
            await s.execute(delete(MonthStatusRow))
            result = await s.stream_scalars(select(EventRow).order_by(EventRow.seq))
            async for row in result:
                event = _stored(row)
                replayed += 1
                key = (event.payload.get("obcina"), event.payload.get("period"))
                if None in key:
                    continue
                new = apply_month_status(state.get(key), event)
                if new is not None:
                    state[key] = new
            for st in state.values():
                s.add(MonthStatusRow(**{f: getattr(st, f) for f in _STATUS_FIELDS}))
        return replayed, len(state)

    async def month_status(self, obcina: str | None, limit: int) -> list[MonthStatus]:
        q = (
            select(MonthStatusRow)
            .order_by(MonthStatusRow.obcina, MonthStatusRow.period)
            .limit(limit)
        )
        if obcina:
            q = q.where(MonthStatusRow.obcina == obcina)
        async with self.db.session() as s:
            return [_status(r) for r in (await s.execute(q)).scalars()]
