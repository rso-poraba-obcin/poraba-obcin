from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Index, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from poraba_common.db import Base

Money = Numeric(16, 2)


class MonthSummaryRow(Base):
    """One municipality-month: payment totals overall and per category."""

    __tablename__ = "month_summary"
    __table_args__ = (Index("ix_month_summary_year", "year"),)

    obcina: Mapped[str] = mapped_column(String(3), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    payment_count: Mapped[int] = mapped_column(Integer)
    gross: Mapped[Decimal] = mapped_column(Money)
    spending: Mapped[Decimal] = mapped_column(Money)
    salary: Mapped[Decimal] = mapped_column(Money)
    tax: Mapped[Decimal] = mapped_column(Money)
    own: Mapped[Decimal] = mapped_column(Money)
    # The part of `spending` paid to builders, and the version of the rule that found them
    construction: Mapped[Decimal | None] = mapped_column(Money)
    construction_rule: Mapped[str | None] = mapped_column(String(16))
    spending_count: Mapped[int] = mapped_column(Integer)
    recipient_count: Mapped[int] = mapped_column(Integer)
    source_sha256: Mapped[str] = mapped_column(String(64))
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    event_occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MonthRecipientRow(Base):
    """Spending of one municipality-month per recipient (replaced with the month)."""

    __tablename__ = "month_recipient"
    __table_args__ = (Index("ix_month_recipient_obcina_year", "obcina", "year"),)

    obcina: Mapped[str] = mapped_column(String(3), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    address: Mapped[str] = mapped_column(Text, primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    payment_count: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Money)
