"""Events published by tzijz-ingest."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from pydantic import Field

from poraba_common.events.envelope import EventPayload


def month_stream_id(obcina: str, period: str) -> str:
    """Aggregate id for one municipality-month block, e.g. `obcina:061:2024-03`."""
    return f"obcina:{obcina}:{period}"


class MonthFetched(EventPayload):
    """A new or changed raw XLSX for (municipality, month) is stored in blob storage."""

    event_type: ClassVar[str] = "tzijz.month.fetched"
    schema_version: ClassVar[int] = 1

    obcina: str = Field(
        description="SURS municipality code, e.g. '061' for Ljubljana", examples=["061"]
    )
    period: str = Field(pattern=r"^\d{4}-\d{2}$", examples=["2024-03"])
    blob_path: str = Field(examples=["061/2024-03/3f2a....xlsx"])
    sha256: str
    size_bytes: int
    source_url: str
    fetched_at: datetime
