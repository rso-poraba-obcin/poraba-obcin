from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    Identity,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from poraba_common.db import Base


class RegisterRow(Base):
    """GURS address register: one row per house number. Replaced as a whole."""

    __tablename__ = "register"

    street: Mapped[str] = mapped_column(Text, primary_key=True)  # a domain.street_key
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    postcode: Mapped[str] = mapped_column(String(4), primary_key=True)
    suffix: Mapped[str] = mapped_column(String(2), primary_key=True)
    post: Mapped[str] = mapped_column(Text)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    is_ambiguous: Mapped[bool] = mapped_column(Boolean)


class RegisterLoadRow(Base):
    __tablename__ = "register_loads"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    blob_path: Mapped[str] = mapped_column(Text)
    source_date: Mapped[date] = mapped_column(Date)
    row_count: Mapped[int] = mapped_column(Integer)
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RecipientRow(Base):
    """An organisation that was paid, and where it is."""

    __tablename__ = "recipients"
    __table_args__ = (
        Index("ix_recipients_name_key", "name_key"),
        Index("ix_recipients_unmatched", "id", postgresql_where=text("needs_match")),
        Index("ix_recipients_status_id", "status", "id"),
        Index("uq_recipients_name_address", "name", "address", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    address: Mapped[str] = mapped_column(Text)
    # Parts of name and address in comparable form; no street if the address has no number
    name_key: Mapped[str] = mapped_column(Text)
    street: Mapped[str | None] = mapped_column(Text)
    number: Mapped[int | None] = mapped_column(Integer)
    suffix: Mapped[str | None] = mapped_column(String(2))
    postcode: Mapped[str | None] = mapped_column(String(4))

    status: Mapped[str] = mapped_column(String(16))
    needs_match: Mapped[bool] = mapped_column(Boolean)  # look it up in the register (again)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(16))
    is_approximate: Mapped[bool] = mapped_column(Boolean)
    asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PopulationRow(Base):
    """People living in a municipality on 1 January or 1 July. Replaced as a whole."""

    __tablename__ = "population"

    sifra: Mapped[str] = mapped_column(String(3), primary_key=True)
    counted_on: Mapped[date] = mapped_column(Date, primary_key=True)
    residents: Mapped[int] = mapped_column(Integer)
    area_km2: Mapped[float] = mapped_column(Float)
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GeoapifyUsageRow(Base):
    """Requests per day, so that a restart does not forget the daily limit."""

    __tablename__ = "geoapify_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    requests: Mapped[int] = mapped_column(Integer)
