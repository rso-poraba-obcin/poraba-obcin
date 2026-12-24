from __future__ import annotations

from collections.abc import AsyncIterable, Sequence
from dataclasses import replace
from datetime import date

from sqlalchemy import (
    ARRAY,
    Integer,
    Select,
    Text,
    bindparam,
    cast,
    func,
    insert,
    or_,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert

from poraba_common.db import Database
from reference_ingest.adapters.tables import (
    GeoapifyUsageRow,
    RecipientRow,
    RegisterLoadRow,
    RegisterRow,
)
from reference_ingest.domain import (
    Location,
    Outcome,
    Place,
    Recipient,
    RegisterLoad,
    RegisterPoint,
    Source,
    Status,
    name_key,
    place_of,
)
from reference_ingest.ports import Unmatched

R = RecipientRow
_LOAD_FIELDS = ("sha256", "blob_path", "source_date", "row_count", "loaded_at")


def _values(outcome: Outcome) -> dict:
    at = outcome.location
    return {
        "status": outcome.status.value,
        "needs_match": False,
        "latitude": at.latitude if at else None,
        "longitude": at.longitude if at else None,
        "source": at.source.value if at else None,
        "is_approximate": bool(at and at.is_approximate),
    }


def _outcome(row: RecipientRow) -> Outcome:
    if row.latitude is None or row.longitude is None:
        return Outcome(Status(row.status))
    location = Location(row.latitude, row.longitude, Source(row.source), row.is_approximate)
    return Outcome(Status(row.status), location)


def _at(place: Place):
    return (
        R.street == place.street,
        R.number == place.number,
        R.suffix == place.suffix,
        R.postcode.is_not_distinct_from(place.postcode),
    )


class SqlRecipients:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def add(self, recipients: Sequence[Recipient]) -> int:
        """Store the ones that are new. Returns how many."""
        rows = []
        for r in recipients:
            place = place_of(r)
            rows.append(
                {
                    "name": r.name,
                    "address": r.address,
                    "name_key": name_key(r.name),
                    "street": place and place.street,
                    "number": place and place.number,
                    "suffix": place and place.suffix,
                    "postcode": place and place.postcode,
                    "status": Status.WAITING.value,
                    "needs_match": True,
                    "is_approximate": False,
                }
            )
        added = 0
        async with self.db.session() as s, s.begin():
            for i in range(0, len(rows), 1000):
                q = (
                    pg_insert(R)
                    .values(rows[i : i + 1000])
                    .on_conflict_do_nothing(index_elements=["name", "address"])
                    .returning(R.name_key, R.postcode)
                )
                new = (await s.execute(q)).all()
                added += len(new)
                # A postcode may tell in which town an address without one is.
                if names := {r.name_key for r in new if r.postcode}:
                    await s.execute(
                        update(R)
                        .where(R.name_key.in_(names), R.status == Status.NOT_FOUND.value)
                        .values(needs_match=True)
                    )
        return added

    async def next_unmatched(self, limit: int) -> list[Unmatched]:
        async with self.db.session() as s:
            rows = list(await s.scalars(select(R).where(R.needs_match).order_by(R.id).limit(limit)))
            names = {r.name_key for r in rows if r.street and not r.postcode}
            known: dict[tuple, set[str]] = {}
            if names:
                q = (
                    select(R.name_key, R.street, R.number, R.suffix, R.postcode)
                    .where(R.name_key.in_(names), R.postcode.is_not(None))
                    .distinct()
                )
                for *key, postcode in (await s.execute(q)).all():
                    known.setdefault(tuple(key), set()).add(postcode)
        return [
            Unmatched(
                Recipient(r.name, r.address),
                frozenset(known.get((r.name_key, r.street, r.number, r.suffix), ())),
                r.asked_at is not None,
            )
            for r in rows
        ]

    async def save(self, outcomes: Sequence[tuple[Recipient, Outcome]]) -> None:
        table = R.__table__
        q = (
            update(table)
            .where(table.c.name == bindparam("n"), table.c.address == bindparam("a"))
            .values(
                {k: bindparam(k) for k in _values(Outcome(Status.WAITING))}
                | {"updated_at": func.now()}
            )
        )
        params = [{"n": r.name, "a": r.address, **_values(o)} for r, o in outcomes]
        async with self.db.session() as s, s.begin():
            await (await s.connection()).execute(q, params)

    async def match_all_again(self) -> None:
        """After the register changed. What Geoapify located stays, it cost a request."""
        async with self.db.session() as s, s.begin():
            await s.execute(
                update(R)
                .where(or_(R.source.is_(None), R.source != Source.GEOAPIFY.value))
                .values(needs_match=True)
            )

    async def next_waiting(self) -> tuple[Recipient, Place] | None:
        q = (
            select(R)
            .where(R.status == Status.WAITING.value, R.needs_match.is_(False))
            .order_by(R.id)
            .limit(1)
        )
        async with self.db.session() as s:
            r = await s.scalar(q)
        if r is None:
            return None
        return Recipient(r.name, r.address), Place(r.street, r.number, r.suffix, r.postcode)

    async def save_answer(self, place: Place, outcome: Outcome) -> int:
        """Geoapify's answer is valid for every recipient that waits at this place."""
        async with self.db.session() as s, s.begin():
            done = await s.execute(
                update(R)
                .where(*_at(place), R.status == Status.WAITING.value, R.needs_match.is_(False))
                .values(**_values(outcome), asked_at=func.now(), updated_at=func.now())
            )
        return done.rowcount

    async def count_request(self, day: date) -> None:
        q = pg_insert(GeoapifyUsageRow).values(day=day, requests=1)
        q = q.on_conflict_do_update(
            index_elements=["day"], set_={"requests": GeoapifyUsageRow.requests + 1}
        )
        async with self.db.session() as s, s.begin():
            await s.execute(q)

    async def requests_on(self, day: date) -> int:
        async with self.db.session() as s:
            row = await s.get(GeoapifyUsageRow, day)
        return row.requests if row else 0

    async def locate(self, recipients: Sequence[Recipient]) -> dict[Recipient, Outcome]:
        pairs = [(r.name, r.address) for r in recipients]
        async with self.db.session() as s:
            rows = await s.scalars(select(R).where(tuple_(R.name, R.address).in_(pairs)))
            return {Recipient(r.name, r.address): _outcome(r) for r in rows}

    async def list(
        self, status: Status | None, source: Source | None, limit: int
    ) -> list[tuple[Recipient, Outcome]]:
        q: Select = select(R).order_by(R.id).limit(limit)
        if status:
            q = q.where(R.status == status.value)
        if source:
            q = q.where(R.source == source.value)
        async with self.db.session() as s:
            return [(Recipient(r.name, r.address), _outcome(r)) for r in await s.scalars(q)]

    async def counts(self) -> list[tuple[Status, Source | None, bool, int]]:
        """How many recipients there are by status, source and whether they are approximate."""
        columns = (R.status, R.source, R.is_approximate)
        q = select(*columns, func.count()).group_by(*columns).order_by(*columns)
        async with self.db.session() as s:
            return [
                (Status(status), Source(source) if source else None, approximate, n)
                for status, source, approximate, n in (await s.execute(q)).all()
            ]


class SqlRegister:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def replace(self, points: AsyncIterable[tuple], load: RegisterLoad) -> int:
        """Swap the whole register in one transaction. Returns the number of addresses."""
        columns = ["postcode", "post", "street", "number", "suffix", "latitude", "longitude"]
        async with self.db.session() as s, s.begin():
            await s.execute(
                text(
                    "CREATE TEMP TABLE new_register (postcode text, post text, street text, "
                    "number int, suffix text, latitude float8, longitude float8) ON COMMIT DROP"
                )
            )
            raw = await (await s.connection()).get_raw_connection()
            await raw.driver_connection.copy_records_to_table(
                "new_register", records=points, columns=columns
            )
            await s.execute(text("TRUNCATE register"))
            # Two places in one postcode can have the same street and number. About 300 m apart
            # or more, it is not clear which one is meant.
            done = await s.execute(
                text(
                    "INSERT INTO register (street, number, postcode, suffix, post, latitude, "
                    "longitude, is_ambiguous) SELECT street, number, postcode, suffix, min(post), "
                    "(array_agg(latitude ORDER BY latitude, longitude))[1], "
                    "(array_agg(longitude ORDER BY latitude, longitude))[1], "
                    "max(latitude) - min(latitude) > 0.003 "
                    "OR max(longitude) - min(longitude) > 0.004 "
                    "FROM new_register GROUP BY street, number, postcode, suffix"
                )
            )
            load = replace(load, row_count=done.rowcount)
            await s.execute(
                insert(RegisterLoadRow).values({f: getattr(load, f) for f in _LOAD_FIELDS})
            )
        async with self.db.session() as s, s.begin():
            await s.execute(text("ANALYZE register"))
        return load.row_count

    async def latest(self) -> RegisterLoad | None:
        q = select(RegisterLoadRow).order_by(RegisterLoadRow.id.desc()).limit(1)
        async with self.db.session() as s:
            row = await s.scalar(q)
        return RegisterLoad(*(getattr(row, f) for f in _LOAD_FIELDS)) if row else None

    async def find(self, places: Sequence[tuple[str, int]]) -> list[RegisterPoint]:
        """All entries at these (street, number) pairs, in every town."""
        if not places:
            return []
        wanted = (
            func.unnest(
                cast([p[0] for p in places], ARRAY(Text)),
                cast([p[1] for p in places], ARRAY(Integer)),
            )
            .table_valued("street", "number")
            .render_derived()
        )
        t = RegisterRow
        q = select(t).join(wanted, (t.street == wanted.c.street) & (t.number == wanted.c.number))
        async with self.db.session() as s:
            return [
                RegisterPoint(
                    street=r.street,
                    number=r.number,
                    suffix=r.suffix,
                    postcode=r.postcode,
                    post=r.post,
                    latitude=r.latitude,
                    longitude=r.longitude,
                    is_ambiguous=r.is_ambiguous,
                )
                for r in await s.scalars(q)
            ]
