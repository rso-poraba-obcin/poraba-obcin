"""The SQL of analytics-api against a real Postgres.

Needs an empty database: TEST_DATABASE_URL=postgresql+asyncpg://postgres:test@localhost/postgres
All tables are created in a schema of their own, which is dropped afterwards.
"""

import os
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import event, text

from analytics_api.adapters import tables
from analytics_api.adapters.repository import SqlAnalytics
from poraba_common.db import Base, Database
from poraba_common.events import (
    Category,
    CategoryTotal,
    RecipientTotal,
    TransactionsMonthReplaced,
    new_envelope,
)

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture
async def repo():
    database, schema = Database(URL), f"test_{uuid.uuid4().hex}"

    @event.listens_for(database.engine.sync_engine, "connect")
    def use_schema(connection, _record):
        connection.cursor().execute(f"SET search_path TO {schema}")

    own = [t.__table__ for t in vars(tables).values() if hasattr(t, "__table__")]
    async with database.engine.begin() as c:
        await c.execute(text(f"CREATE SCHEMA {schema}"))
        await c.run_sync(Base.metadata.create_all, tables=own)
    yield SqlAnalytics(database)
    async with database.engine.begin() as c:
        await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    await database.close()


def _month(obcina: str, period: str, **amounts: int):
    names = {"builder": "VG5 D.O.O.", "builder_long": "VG5, GRADNJA, D.O.O.", "shop": "PETROL D.D."}
    recipients = [
        RecipientTotal(name=names[k], address="X 1", count=1, amount=Decimal(v))
        for k, v in amounts.items()
    ]
    zero = CategoryTotal(count=0, amount=Decimal(0))
    total = CategoryTotal(count=len(recipients), amount=Decimal(sum(amounts.values())))
    payload = TransactionsMonthReplaced(
        obcina=obcina,
        period=period,
        source_sha256="sha",
        payment_count=len(recipients),
        gross_amount=total.amount,
        totals=dict.fromkeys(Category, zero) | {Category.SPENDING: total},
        recipients=recipients,
    )
    return new_envelope(payload, producer="processing", stream_id=f"obcina:{obcina}:{period}")


async def test_construction_is_part_of_the_month_and_can_be_counted_again(repo):
    await repo.apply_month(_month("061", "2025-01", builder=100, builder_long=20, shop=5))
    await repo.apply_month(_month("061", "2025-02", shop=7))
    assert await repo.count_construction() == 0
    async with repo.db.session() as s, s.begin():  # as after the migration, or with another rule
        await s.execute(
            text("UPDATE month_summary SET construction = NULL, construction_rule = NULL")
        )
    assert (await repo.years())[0].totals.construction == 0
    assert await repo.count_construction() == 2
    assert [m.totals.construction for m in await repo.months("061", 2025)] == [120, 0]
    assert (await repo.years())[0].totals.construction == 120
    assert await repo.count_construction() == 0


async def test_years_are_compared_by_the_months_they_share(repo):
    await repo.apply_month(_month("061", "2024-01", shop=10))
    await repo.apply_month(_month("061", "2024-12", shop=1000))
    await repo.apply_month(_month("061", "2025-01", builder=30))
    await repo.apply_month(_month("061", "2025-02", shop=5))
    first, second = await repo.yearly_spending()
    assert (first.year, first.months, first.spending, first.spending_before) == (
        2024,
        2,
        1010,
        None,
    )
    assert (second.months, second.spending, second.construction) == (2, 35, 30)
    assert (second.spending_same_months, second.spending_before) == (30, 10)  # January only
    assert (second.construction_same_months, second.construction_before) == (30, 0)


async def test_top_recipients_of_several_municipalities(repo):
    await repo.apply_month(_month("061", "2025-01", builder=100, shop=5))
    await repo.apply_month(_month("061", "2025-02", shop=200))
    await repo.apply_month(_month("070", "2025-01", builder=1, builder_long=2, shop=3))
    found = await repo.top_recipients(["061", "070", "001"], 2025, 2)
    assert [(r.name, r.amount, r.months) for r in found["061"]] == [
        ("PETROL D.D.", 205, 2),
        ("VG5 D.O.O.", 100, 1),
    ]
    assert [r.amount for r in found["070"]] == [3, 2] and found["001"] == []
