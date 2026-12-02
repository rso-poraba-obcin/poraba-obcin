"""Events produced by processing.

`SourceFileReceived` stays inside processing's event store. `TransactionsMonthReplaced`
is stored there too and also published to NATS (subject = event type, stream
TRANSACTIONS) for analytics-api.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from poraba_common.events.envelope import EventPayload


class Category(StrEnum):
    """What a payment is, from the point of view of "what did the municipality spend on".

    Only `spending` is real spending on goods, services, transfers and investments.
    The other three are filtered out of the "net" figures.
    """

    SPENDING = "spending"  # everything not below
    SALARY = "salary"  # wages paid to employees (individuals)
    TAX = "tax"  # taxes and social contributions (PDP tax accounts, VAT)
    OWN = "own"  # transfers to its own accounts, deposits


class SourceFileReceived(EventPayload):
    """processing accepted a raw XLSX for a municipality-month block."""

    event_type: ClassVar[str] = "processing.source_file.received"
    schema_version: ClassVar[int] = 1

    obcina: str
    period: str
    blob_path: str
    sha256: str
    row_count: int


class CategoryTotal(BaseModel):
    model_config = ConfigDict(frozen=True)

    count: int
    amount: Decimal = Field(description="EUR, 2 decimals")


class RecipientTotal(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(description="Recipient as written by UJP, e.g. 'KOMUNALA KRANJ, D.O.O.'")
    address: str
    count: int
    amount: Decimal


class TransactionsMonthReplaced(EventPayload):
    """All payments of one municipality-month were (re)parsed and replace the previous block.

    Carries the month's totals per category and the totals per recipient of the
    `spending` category, so consumers never need processing's payment table.
    """

    event_type: ClassVar[str] = "transactions.month.replaced"
    schema_version: ClassVar[int] = 1

    obcina: str = Field(examples=["061"])
    period: str = Field(pattern=r"^\d{4}-\d{2}$", examples=["2016-01"])
    source_sha256: str
    payment_count: int
    gross_amount: Decimal = Field(description="Sum of all payments")
    totals: dict[Category, CategoryTotal]
    recipients: list[RecipientTotal] = Field(description="Spending only, largest first")
