from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import Select, delete, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from analytics_api import builders
from analytics_api.adapters.tables import MonthRecipientRow, MonthSummaryRow
from analytics_api.domain import (
    MonthTotals,
    MunicipalityTotals,
    RecipientSpending,
    Totals,
    YearCoverage,
    YearSpending,
)
from poraba_common.db import Database
from poraba_common.events import Category, Envelope, TransactionsMonthReplaced

S = MonthSummaryRow


def _totals_columns():
    return (
        func.count().label("months"),
        func.sum(S.payment_count).label("payments"),
        func.sum(S.gross).label("gross"),
        func.sum(S.spending).label("spending"),
        func.sum(S.salary).label("salary"),
        func.sum(S.tax).label("tax"),
        func.sum(S.own).label("own"),
        func.coalesce(func.sum(S.construction), 0).label("construction"),
    )


def _totals(r) -> Totals:
    return Totals(r.months, r.payments, r.gross, r.spending, r.salary, r.tax, r.own, r.construction)


class SqlAnalytics:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------ write (events)

    async def apply_month(self, envelope: Envelope[TransactionsMonthReplaced]) -> bool:
        """Replace one municipality-month with the event's data, in one transaction.

        Returns False (and changes nothing) if a newer event for the same month was
        already applied: events can arrive out of order or be redelivered.
        """
        p = envelope.payload
        async with self.db.session() as s, s.begin():
            current = await s.scalar(
                select(S.event_occurred_at)
                .where(S.obcina == p.obcina, S.period == p.period)
                .with_for_update()
            )
            if current is not None and current > envelope.occurred_at:
                return False
            values = {
                "obcina": p.obcina,
                "period": p.period,
                "year": int(p.period[:4]),
                "payment_count": p.payment_count,
                "gross": p.gross_amount,
                "spending": p.totals[Category.SPENDING].amount,
                "salary": p.totals[Category.SALARY].amount,
                "tax": p.totals[Category.TAX].amount,
                "own": p.totals[Category.OWN].amount,
                "construction": sum(
                    (r.amount for r in p.recipients if builders.is_builder(r.name)), Decimal(0)
                ),
                "construction_rule": builders.rule_version(),
                "spending_count": p.totals[Category.SPENDING].count,
                "recipient_count": len(p.recipients),
                "source_sha256": p.source_sha256,
                "event_id": envelope.event_id,
                "event_occurred_at": envelope.occurred_at,
                "updated_at": func.now(),
            }
            await s.execute(
                pg_insert(S)
                .values(**values)
                .on_conflict_do_update(index_elements=["obcina", "period"], set_=values)
            )
            await s.execute(
                delete(MonthRecipientRow).where(
                    MonthRecipientRow.obcina == p.obcina, MonthRecipientRow.period == p.period
                )
            )
            if p.recipients:
                await s.execute(
                    insert(MonthRecipientRow),
                    [
                        {
                            "obcina": p.obcina,
                            "period": p.period,
                            "year": int(p.period[:4]),
                            "name": r.name,
                            "address": r.address,
                            "payment_count": r.count,
                            "amount": r.amount,
                        }
                        for r in p.recipients
                    ],
                )
        return True

    async def count_construction(self) -> int:
        """Find the builders again in months counted with another rule. Returns how many months.

        One replica does it, the others find nothing left.
        """
        version, R = builders.rule_version(), MonthRecipientRow
        outdated = or_(S.construction_rule.is_(None), S.construction_rule != version)
        async with self.db.session() as s, s.begin():
            await s.execute(select(func.pg_advisory_xact_lock(func.hashtext("construction"))))
            if not await s.scalar(select(func.count()).where(outdated)):
                return 0
            names = (await s.scalars(select(R.name).distinct())).all()
            found = [{"name": n} for n in names if builders.is_builder(n)]
            await s.execute(text("CREATE TEMP TABLE builder (name text) ON COMMIT DROP"))
            if found:
                await s.execute(text("INSERT INTO builder VALUES (:name)"), found)
            paid = (
                select(R.obcina, R.period, func.sum(R.amount).label("amount"))
                .where(R.name.in_(text("SELECT name FROM builder")))
                .group_by(R.obcina, R.period)
                .subquery()
            )
            of_month = (
                select(paid.c.amount)
                .where(paid.c.obcina == S.obcina, paid.c.period == S.period)
                .scalar_subquery()
            )
            done = await s.execute(
                update(S)
                .where(outdated)
                .values(
                    construction=func.coalesce(of_month, 0),
                    construction_rule=version,
                    updated_at=S.updated_at,
                )
                .execution_options(synchronize_session=False)
            )
            return done.rowcount

    # ------------------------------------------------------------------ read (queries)

    async def _all(self, q: Select) -> list:
        async with self.db.session() as s:
            return list((await s.execute(q)).all())

    async def years(self) -> list[YearCoverage]:
        q = (
            select(
                S.year, func.count(S.obcina.distinct()).label("municipalities"), *_totals_columns()
            )
            .group_by(S.year)
            .order_by(S.year)
        )
        return [YearCoverage(r.year, r.municipalities, _totals(r)) for r in await self._all(q)]

    async def municipalities(self, year: int) -> list[MunicipalityTotals]:
        q = select(S.obcina, *_totals_columns()).where(S.year == year).group_by(S.obcina)
        return [MunicipalityTotals(r.obcina, _totals(r)) for r in await self._all(q)]

    async def months(self, obcina: str, year: int) -> list[MonthTotals]:
        q = (
            select(S.period, *_totals_columns())
            .where(S.obcina == obcina, S.year == year)
            .group_by(S.period)
            .order_by(S.period)
        )
        return [MonthTotals(r.period, _totals(r)) for r in await self._all(q)]

    async def yearly_spending(self) -> list[YearSpending]:
        """Every year of every municipality, next to the same months of the year before."""
        before = aliased(S)
        both = before.obcina.is_not(None)

        def total(column, *only):
            return func.coalesce(func.sum(column).filter(*only) if only else func.sum(column), 0)

        q = (
            select(
                S.obcina,
                S.year,
                func.count().label("months"),
                total(S.spending).label("spending"),
                total(S.construction).label("construction"),
                total(S.spending, both).label("spending_same_months"),
                total(S.construction, both).label("construction_same_months"),
                func.sum(before.spending).label("spending_before"),
                func.sum(before.construction).label("construction_before"),
            )
            .outerjoin(
                before,
                (before.obcina == S.obcina)
                & (before.year == S.year - 1)
                & (func.right(before.period, 2) == func.right(S.period, 2)),
            )
            .group_by(S.obcina, S.year)
            .order_by(S.obcina, S.year)
        )
        return [YearSpending(**r._mapping) for r in await self._all(q)]

    async def top_recipients(
        self, obcine: Sequence[str], year: int, limit: int
    ) -> dict[str, list[RecipientSpending]]:
        """`recipients` for several municipalities in one query."""
        R = MonthRecipientRow
        amount = func.sum(R.amount)
        place = func.row_number().over(partition_by=R.obcina, order_by=(amount.desc(), R.name))
        ranked = (
            select(
                R.obcina,
                R.name,
                func.max(R.address).label("address"),
                func.sum(R.payment_count).label("payments"),
                amount.label("amount"),
                func.count(R.period.distinct()).label("months"),
                place.label("place"),
            )
            .where(R.obcina.in_(obcine), R.year == year)
            .group_by(R.obcina, R.name)
            .subquery()
        )
        q = select(ranked).where(ranked.c.place <= limit).order_by(ranked.c.obcina, ranked.c.place)
        found: dict[str, list[RecipientSpending]] = {o: [] for o in obcine}
        for r in await self._all(q):
            found[r.obcina].append(
                RecipientSpending(r.name, r.address, r.payments, r.amount, r.months)
            )
        return found

    async def recipients(
        self, obcina: str, year: int, limit: int, month: int | None = None
    ) -> list[RecipientSpending]:
        R = MonthRecipientRow
        where = [R.obcina == obcina, R.year == year]
        if month is not None:
            where.append(R.period == f"{year}-{month:02d}")
        amount = func.sum(R.amount)
        q = (
            select(
                R.name,
                func.max(R.address).label("address"),
                func.sum(R.payment_count).label("payments"),
                amount.label("amount"),
                func.count(R.period.distinct()).label("months"),
            )
            .where(*where)
            .group_by(R.name)
            .order_by(amount.desc(), R.name)
            .limit(limit)
        )
        return [
            RecipientSpending(r.name, r.address, r.payments, r.amount, r.months)
            for r in await self._all(q)
        ]

    async def recipients_by_address(
        self, obcina: str, year: int, limit: int, month: int | None = None
    ) -> list[tuple[str, str, Decimal]]:
        """Largest (name, address, amount). Unlike `recipients`, one name can have several
        addresses, because every address is its own place on the map."""
        R = MonthRecipientRow
        where = [R.obcina == obcina, R.year == year]
        if month is not None:
            where.append(R.period == f"{year}-{month:02d}")
        amount = func.sum(R.amount)
        q = (
            select(R.name, R.address, amount.label("amount"))
            .where(*where)
            .group_by(R.name, R.address)
            .having(amount > 0)
            .order_by(amount.desc(), R.name, R.address)
            .limit(limit)
        )
        return [(r.name, r.address, r.amount) for r in await self._all(q)]

    async def recipient_addresses(self, obcina: str) -> list[tuple[str, str]]:
        """Every (name, address) this municipality has ever paid."""
        R = MonthRecipientRow
        q = select(R.name, R.address).where(R.obcina == obcina).distinct()
        return [(r.name, r.address) for r in await self._all(q)]
