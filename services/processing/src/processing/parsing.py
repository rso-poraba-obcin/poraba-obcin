"""XLSX parsing of UJP TZIJZ exports.

Layout of a real export (sheet "Podatki"):

    row 1  Datum od | <date>
    row 2  Datum do | <date>
    row 3  Plačnik  | <tax number> | <name>
    row 4  (empty)
    row 5  # | DATUM | ZNESEK | VALUTA | RAČUN | PREJEMNIK | SEDEŽ | NAMEN
    row 6+ one payment per row

For now only payment rows are counted; column mapping and noise filtering come next.
"""

from __future__ import annotations

import io

from openpyxl import load_workbook

HEADER_MARKER = "ZNESEK"  # the amount column; present in the header row only


def count_data_rows(data: bytes) -> int:
    """Number of payment rows below the header row (0 for a month without payments)."""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        rows = [r for r in ws.iter_rows(values_only=True) if any(c is not None for c in r)]
        for i, row in enumerate(rows):
            if any(isinstance(c, str) and c.strip().upper() == HEADER_MARKER for c in row):
                return len(rows) - i - 1
        return max(len(rows) - 1, 0)  # no recognised header: assume one header row
    finally:
        wb.close()
