from __future__ import annotations

from sqlalchemy import select

from poraba_common.db import Database
from tzijz_ingest.adapters.tables import FetchRow
from tzijz_ingest.domain import Fetch, FetchStatus, MonthKey

_FIELDS = (
    "status",
    "source_url",
    "sha256",
    "size_bytes",
    "blob_path",
    "error",
    "started_at",
    "finished_at",
)


def _to_domain(row: FetchRow) -> Fetch:
    return Fetch(
        id=row.id,
        key=MonthKey(row.obcina, row.period),
        status=FetchStatus(row.status),
        source_url=row.source_url,
        started_at=row.started_at,
        finished_at=row.finished_at,
        sha256=row.sha256,
        size_bytes=row.size_bytes,
        blob_path=row.blob_path,
        error=row.error,
    )


class SqlFetchRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def add(self, fetch: Fetch) -> Fetch:
        async with self.db.session() as s, s.begin():
            row = FetchRow(obcina=fetch.key.obcina, period=fetch.key.period)
            for f in _FIELDS:
                setattr(row, f, getattr(fetch, f))
            s.add(row)
            await s.flush()
            fetch.id = row.id
        return fetch

    async def update(self, fetch: Fetch) -> None:
        async with self.db.session() as s, s.begin():
            row = await s.get_one(FetchRow, fetch.id)
            for f in _FIELDS:
                setattr(row, f, getattr(fetch, f))

    async def last_published(self, key: MonthKey) -> Fetch | None:
        q = (
            select(FetchRow)
            .where(
                FetchRow.obcina == key.obcina,
                FetchRow.period == key.period,
                FetchRow.status == FetchStatus.PUBLISHED,
            )
            .order_by(FetchRow.id.desc())
            .limit(1)
        )
        async with self.db.session() as s:
            row = (await s.execute(q)).scalar_one_or_none()
        return _to_domain(row) if row else None

    async def get(self, fetch_id: int) -> Fetch | None:
        async with self.db.session() as s:
            row = await s.get(FetchRow, fetch_id)
        return _to_domain(row) if row else None

    async def list(self, obcina: str | None, period: str | None, limit: int) -> list[Fetch]:
        q = select(FetchRow).order_by(FetchRow.id.desc()).limit(limit)
        if obcina:
            q = q.where(FetchRow.obcina == obcina)
        if period:
            q = q.where(FetchRow.period == period)
        async with self.db.session() as s:
            rows = (await s.execute(q)).scalars().all()
        return [_to_domain(r) for r in rows]
