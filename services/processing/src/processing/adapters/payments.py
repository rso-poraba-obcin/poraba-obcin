"""Payments read model: block replace with COPY, and queries for the payment list API."""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from poraba_common.db import Database
from processing.adapters.tables import PaymentRow
from processing.transactions import CategorizedPayment

_COLUMNS = [
    "obcina",
    "period",
    "line_no",
    "paid_on",
    "amount",
    "currency",
    "account",
    "recipient",
    "address",
    "purpose",
    "category",
]


async def replace_block(
    s: AsyncSession, obcina: str, period: str, items: list[CategorizedPayment]
) -> None:
    """Swap all payments of one municipality-month, inside the caller's transaction.

    Uses Postgres COPY (asyncpg) instead of INSERTs: ~1 M rows per year would otherwise
    take minutes.
    """
    await s.execute(
        delete(PaymentRow).where(PaymentRow.obcina == obcina, PaymentRow.period == period)
    )
    if not items:
        return
    records = [
        (
            obcina,
            period,
            it.payment.line_no,
            it.payment.paid_on,
            it.payment.amount,
            it.payment.currency[:3],
            it.payment.account,
            it.payment.recipient,
            it.payment.address,
            it.payment.purpose,
            it.category.value,
        )
        for it in items
    ]
    conn = await s.connection()
    raw = await conn.get_raw_connection()
    await raw.driver_connection.copy_records_to_table(
        PaymentRow.__tablename__, records=records, columns=_COLUMNS
    )


class SqlPayments:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def list(
        self,
        obcina: str,
        period: str | None,
        category: str | None,
        limit: int,
        offset: int,
        largest_first: bool = False,
    ) -> tuple[int, list[PaymentRow]]:
        where = [PaymentRow.obcina == obcina]
        if period:
            where.append(PaymentRow.period == period)
        if category:
            where.append(PaymentRow.category == category)
        order = [PaymentRow.paid_on, PaymentRow.period, PaymentRow.line_no]
        if largest_first:
            order.insert(0, PaymentRow.amount.desc())
        q = select(PaymentRow).where(*where).order_by(*order).limit(limit).offset(offset)
        async with self.db.session() as s:
            total = await s.scalar(select(func.count()).select_from(PaymentRow).where(*where))
            rows = list((await s.execute(q)).scalars())
        return total or 0, rows
