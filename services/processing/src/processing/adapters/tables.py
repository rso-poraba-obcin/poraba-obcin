from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from poraba_common.db import Base


class EventRow(Base):
    """Write model: append-only event store."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("event_id"),
        UniqueConstraint("stream_id", "version"),
        UniqueConstraint("causation_id", "event_type"),
    )

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    stream_id: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(Text, index=True)
    schema_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB)
    causation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class MonthStatusRow(Base):
    """Read model: latest known raw file per municipality-month. Rebuildable from events."""

    __tablename__ = "month_status"

    obcina: Mapped[str] = mapped_column(String(3), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    stream_version: Mapped[int] = mapped_column(Integer)
    files_received: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    blob_path: Mapped[str] = mapped_column(Text)
    row_count: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PaymentRow(Base):
    """Read model: every payment of the latest file per municipality-month.

    Replaced block-wise (DELETE + COPY of one municipality-month) whenever a month is
    (re)processed; rebuildable from the archived raw files.
    """

    __tablename__ = "payments"
    __table_args__ = (Index("ix_payments_obcina_period_category", "obcina", "period", "category"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    obcina: Mapped[str] = mapped_column(String(3))
    period: Mapped[str] = mapped_column(String(7))
    line_no: Mapped[int] = mapped_column(Integer)
    paid_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3))
    account: Mapped[str] = mapped_column(Text)
    recipient: Mapped[str] = mapped_column(Text)
    address: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(16))
