from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import delete, func, insert, select

from poraba_common.db import Database
from reference_ingest.adapters.tables import PopulationRow
from reference_ingest.domain import PopulationCount, PopulationState

P = PopulationRow


class SqlPopulation:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def replace(self, counts: Sequence[PopulationCount], loaded_at: datetime) -> None:
        """SURS corrects old numbers too, so everything is replaced, in one transaction."""
        async with self.db.session() as s, s.begin():
            await s.execute(delete(P))
            await s.execute(
                insert(P),
                [
                    {
                        "sifra": c.sifra,
                        "counted_on": c.counted_on,
                        "residents": c.residents,
                        "area_km2": c.area_km2,
                        "loaded_at": loaded_at,
                    }
                    for c in counts
                ],
            )

    async def state(self) -> PopulationState | None:
        """The newest numbers in short, None = nothing loaded yet."""
        newest = select(func.max(P.counted_on)).scalar_subquery()
        q = select(
            func.max(P.counted_on), func.count(), func.sum(P.residents), func.max(P.loaded_at)
        ).where(P.counted_on == newest)
        async with self.db.session() as s:
            counted_on, municipalities, residents, loaded_at = (await s.execute(q)).one()
        if counted_on is None:
            return None
        return PopulationState(counted_on, municipalities, residents, loaded_at)

    async def yearly(self, since: int) -> dict[date, list[PopulationCount]]:
        """The latest count of every year since `since`, oldest first."""
        days = (
            select(func.max(P.counted_on))
            .where(P.counted_on >= date(since, 1, 1))
            .group_by(func.extract("year", P.counted_on))
        )
        q = select(P).where(P.counted_on.in_(days)).order_by(P.counted_on, P.sifra)
        found: dict[date, list[PopulationCount]] = {}
        async with self.db.session() as s:
            for r in await s.scalars(q):
                found.setdefault(r.counted_on, []).append(
                    PopulationCount(r.sifra, r.counted_on, r.residents, r.area_km2)
                )
        return found
