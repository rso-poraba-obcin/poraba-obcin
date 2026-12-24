"""The SQL of reference-ingest against a real Postgres.

Needs an empty database: TEST_DATABASE_URL=postgresql+asyncpg://postgres:test@localhost/postgres
All tables are created in a schema of their own, which is dropped afterwards.
"""

import os
import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event, text

from poraba_common.db import Base, Database
from reference_ingest.adapters import tables
from reference_ingest.adapters.population import SqlPopulation
from reference_ingest.adapters.repository import SqlRecipients, SqlRegister
from reference_ingest.domain import (
    Location,
    Outcome,
    Place,
    PopulationCount,
    Recipient,
    RegisterLoad,
    Source,
    Status,
)

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")

DAY = date(2026, 12, 20)
OLD = Recipient("BANKA X D.D.", "TRG REPUBLIKE 002, 1000 LJUBLJANA")
NEW = Recipient("BANKA X, D.D.", "TRG REPUBLIKE 2")
MISSING = Recipient("MARIBORSKA KNJIŽNICA", "ROTOVŠKI TRG 2")
HERE = Location(46.05, 14.5, Source.REGISTER)


@pytest.fixture
async def db():
    database, schema = Database(URL), f"test_{uuid.uuid4().hex}"

    @event.listens_for(database.engine.sync_engine, "connect")
    def use_schema(connection, _record):
        connection.cursor().execute(f"SET search_path TO {schema}")

    own = [t.__table__ for t in vars(tables).values() if hasattr(t, "__table__")]
    async with database.engine.begin() as c:
        await c.execute(text(f"CREATE SCHEMA {schema}"))
        await c.run_sync(Base.metadata.create_all, tables=own)
    yield database
    async with database.engine.begin() as c:
        await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    await database.close()


async def _rows(*rows):
    for row in rows:
        yield row


async def test_register_is_replaced_and_searched(db):
    register = SqlRegister(db)
    assert await register.latest() is None and await register.find([]) == []
    load = RegisterLoad("sha", "path", DAY, 0, datetime.now(UTC))
    rows = [
        ("1000", "Ljubljana", "GLAVNI TRG", 1, "", 46.05, 14.50),
        ("3000", "Celje", "GLAVNI TRG", 1, "A", 46.23, 15.26),
        ("1230", "Domžale", "BISTRISKA C", 1, "", 46.10, 14.60),
        ("1230", "Domžale", "BISTRISKA C", 1, "", 46.15, 14.60),
    ]
    assert await register.replace(_rows(*rows), load) == 3
    assert (await register.latest()).row_count == 3
    found = await register.find([("GLAVNI TRG", 1), ("BISTRISKA C", 1), ("GLAVNI TRG", 9)])
    assert {(p.postcode, p.suffix, p.is_ambiguous) for p in found} == {
        ("1000", "", False),
        ("3000", "A", False),
        ("1230", "", True),
    }
    assert await register.replace(_rows(rows[0]), load) == 1
    assert len(await register.find([("GLAVNI TRG", 1)])) == 1


async def test_a_failed_replacement_keeps_the_old_register(db):
    register = SqlRegister(db)
    load = RegisterLoad("sha", "path", DAY, 0, datetime.now(UTC))
    await register.replace(_rows(("1000", "Ljubljana", "LAVA", 1, "", 46.0, 14.5)), load)

    async def broken():
        yield ("1000", "Ljubljana", "LAVA", 2, "", 46.0, 14.5)
        raise ValueError("cut off")

    with pytest.raises(ValueError, match="cut off"):
        await register.replace(broken(), load)
    assert len(await register.find([("LAVA", 1)])) == 1


async def test_recipients_from_collected_to_located(db):
    repo = SqlRecipients(db)
    assert await repo.add([NEW, MISSING]) == 2
    assert await repo.add([NEW]) == 0
    assert len(await repo.next_unmatched(1)) == 1
    await repo.save([(NEW, Outcome(Status.NOT_FOUND)), (MISSING, Outcome(Status.WAITING))])
    assert await repo.next_unmatched(10) == []

    # An older payment of the same recipient tells the town, so the newer one is tried again.
    assert await repo.add([OLD]) == 1
    again = {u.recipient: u.known_postcodes for u in await repo.next_unmatched(10)}
    assert again.keys() == {NEW, OLD} and again[NEW] == {"1000"}
    await repo.save([(NEW, Outcome(Status.LOCATED, HERE)), (OLD, Outcome(Status.LOCATED, HERE))])

    unknown = Recipient("X", "Y")
    found = await repo.locate([NEW, MISSING, unknown])
    assert found == {NEW: Outcome(Status.LOCATED, HERE), MISSING: Outcome(Status.WAITING)}


async def test_geoapify_answers_and_usage(db):
    repo = SqlRecipients(db)
    same_place = Recipient("KNJIŽNICA MARIBOR", "ROTOVŠKI TRG 002")
    await repo.add([MISSING, same_place])
    assert await repo.next_waiting() is None  # the register comes first
    await repo.save([(r, Outcome(Status.WAITING)) for r in (MISSING, same_place)])
    recipient, place = await repo.next_waiting()
    assert (recipient, place) == (MISSING, Place("ROTOVSKI TRG", 2))

    assert await repo.requests_on(DAY) == 0
    await repo.count_request(DAY)
    await repo.count_request(DAY)
    assert await repo.requests_on(DAY) == 2

    answer = Outcome(Status.LOCATED, Location(46.55, 15.64, Source.GEOAPIFY, True))
    assert await repo.save_answer(place, answer) == 2
    assert await repo.next_waiting() is None
    assert await repo.counts() == [(Status.LOCATED, Source.GEOAPIFY, True, 2)]
    assert len(await repo.list(Status.LOCATED, Source.GEOAPIFY, 10)) == 2

    # A new register matches everything again, but not what Geoapify located.
    await repo.add([NEW])
    await repo.save([(NEW, Outcome(Status.LOCATED, HERE))])
    await repo.match_all_again()
    assert [u.recipient for u in await repo.next_unmatched(10)] == [NEW]


async def test_population_is_replaced_and_every_year_has_its_latest_count(db):
    repo, loaded = SqlPopulation(db), datetime(2026, 12, 24, tzinfo=UTC)
    assert await repo.state() is None and await repo.yearly(2016) == {}
    old = PopulationCount("061", date(2015, 7, 1), 1, 275)
    await repo.replace([old], loaded)
    january, july = date(2025, 1, 1), date(2025, 7, 1)
    counts = [
        PopulationCount(sifra, day, n, 10.0)
        for day, n in ((january, 100), (july, 110), (date(2026, 1, 1), 120))
        for sifra in ("061", "070")
    ]
    await repo.replace([old, *counts], loaded)
    state = await repo.state()
    assert (state.counted_on, state.municipalities, state.residents) == (date(2026, 1, 1), 2, 240)
    assert list(await repo.yearly(2016)) == [july, date(2026, 1, 1)]
