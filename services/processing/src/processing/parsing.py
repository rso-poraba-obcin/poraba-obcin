"""XLSX parsing of UJP TZIJZ exports.

Layout of a real export (sheet "Podatki"):

    row 1  Datum od | <date>
    row 2  Datum do | <date>
    row 3  Plačnik  | <tax number> | <name>
    row 4  (empty)
    row 5  # | DATUM | ZNESEK | VALUTA | RAČUN | PREJEMNIK | SEDEŽ | NAMEN
    row 6+ one payment per row

Columns are located by header name, not position, so a reordered export still parses.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from openpyxl import load_workbook

HEADER_MARKER = "ZNESEK"  # the amount column; present in the header row only
COLUMNS = {
    "DATUM": "date",
    "ZNESEK": "amount",
    "VALUTA": "currency",
    "RAČUN": "account",
    "PREJEMNIK": "recipient",
    "SEDEŽ": "address",
    "NAMEN": "purpose",
}
REQUIRED = {"date", "amount", "recipient"}


class ParseError(ValueError):
    """The file is not a TZIJZ export we understand."""


@dataclass(frozen=True)
class Payment:
    line_no: int
    paid_on: date
    amount: Decimal
    currency: str
    account: str
    recipient: str
    address: str
    purpose: str


@dataclass(frozen=True)
class ParsedFile:
    payer_tax_number: str | None
    payer_name: str
    payments: list[Payment]


def _text(v: object) -> str:
    return "" if v is None else str(v).strip()


def _amount(v: object) -> Decimal:
    if isinstance(v, int | float):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    s = _text(v).replace(".", "").replace(",", ".")  # "1.688,28" -> "1688.28"
    return Decimal(s).quantize(Decimal("0.01"))


def _date(v: object) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return datetime.strptime(_text(v), "%d.%m.%Y").date()


def parse_payments(data: bytes) -> ParsedFile:
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        rows = [
            r for r in wb.worksheets[0].iter_rows(values_only=True) if any(c is not None for c in r)
        ]
    finally:
        wb.close()

    payer_tax, payer_name = None, ""
    header_at = None
    for i, row in enumerate(rows):
        cells = [_text(c) for c in row]
        if cells and cells[0].upper() == "PLAČNIK":
            payer_tax = cells[1] if len(cells) > 1 and cells[1] else None
            payer_name = cells[2] if len(cells) > 2 else ""
        if HEADER_MARKER in (c.upper() for c in cells):
            header_at = i
            break
    if header_at is None:
        raise ParseError("no header row with ZNESEK found")

    index = {
        COLUMNS[name.upper()]: col
        for col, name in enumerate(_text(c) for c in rows[header_at])
        if name.upper() in COLUMNS
    }
    if missing := REQUIRED - index.keys():
        raise ParseError(f"missing columns: {sorted(missing)}")

    def cell(row: tuple, field: str) -> object:
        col = index.get(field)
        return row[col] if col is not None and col < len(row) else None

    payments = [
        Payment(
            line_no=n,
            paid_on=_date(cell(row, "date")),
            amount=_amount(cell(row, "amount")),
            currency=_text(cell(row, "currency")) or "EUR",
            account=_text(cell(row, "account")),
            recipient=_text(cell(row, "recipient")),
            address=_text(cell(row, "address")),
            purpose=_text(cell(row, "purpose")),
        )
        for n, row in enumerate(rows[header_at + 1 :], start=1)
    ]
    return ParsedFile(payer_tax, payer_name, payments)
