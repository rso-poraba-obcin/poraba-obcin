from __future__ import annotations

import calendar
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

_PERIOD = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_OBCINA = re.compile(r"^\d{3}$")


class FetchStatus(StrEnum):
    RUNNING = "running"
    STORED = "stored"  # raw file in blob storage, event not yet published
    PUBLISHED = "published"  # new/changed file, MonthFetched published
    UNCHANGED = "unchanged"  # same hash as the last published file
    NOT_FOUND = "not_found"  # UJP has no data for this month (yet)
    FAILED = "failed"


@dataclass(frozen=True)
class MonthKey:
    """One block of payments: a municipality (SURS code) and a calendar month."""

    obcina: str
    period: str

    def __post_init__(self) -> None:
        if not _OBCINA.match(self.obcina):
            raise ValueError(f"invalid municipality code {self.obcina!r}, expected 3 digits")
        if not _PERIOD.match(self.period):
            raise ValueError(f"invalid period {self.period!r}, expected YYYY-MM")

    @property
    def first_day(self) -> date:
        y, m = map(int, self.period.split("-"))
        return date(y, m, 1)

    @property
    def last_day(self) -> date:
        y, m = map(int, self.period.split("-"))
        return date(y, m, calendar.monthrange(y, m)[1])


def content_sha256(data: bytes) -> str:
    """Hash of what a file says, not of how it was packed.

    UJP builds each XLSX on the fly, so two downloads of the same data differ in the
    zip entry timestamps and get different byte hashes. For zip-based files (XLSX) we
    hash the sorted entry names and their uncompressed contents instead, so unchanged
    data keeps the same hash. Anything else is hashed as raw bytes.
    """
    h = hashlib.sha256()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in sorted(zf.namelist()):
                h.update(name.encode())
                h.update(b"\0")
                h.update(zf.read(name))
                h.update(b"\0")
    except zipfile.BadZipFile:
        return hashlib.sha256(data).hexdigest()
    return h.hexdigest()


@dataclass(frozen=True)
class RawFile:
    data: bytes
    source_url: str

    @property
    def sha256(self) -> str:
        return content_sha256(self.data)

    def blob_path(self, key: MonthKey) -> str:
        # Content-addressed: re-uploading the same file is idempotent.
        return f"{key.obcina}/{key.period}/{self.sha256[:16]}.xlsx"


@dataclass
class Fetch:
    id: int | None
    key: MonthKey
    status: FetchStatus
    source_url: str
    started_at: datetime
    finished_at: datetime | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    blob_path: str | None = None
    error: str | None = None
