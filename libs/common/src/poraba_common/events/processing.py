"""Domain events recorded in the processing event store.

These are stored in processing's own event store (the write model). The ones other
services care about (e.g. `transactions.month.replaced`, coming in P1) are also
published to NATS.
"""

from __future__ import annotations

from typing import ClassVar

from poraba_common.events.envelope import EventPayload


class SourceFileReceived(EventPayload):
    """processing accepted a raw XLSX for a municipality-month block."""

    event_type: ClassVar[str] = "processing.source_file.received"
    schema_version: ClassVar[int] = 1

    obcina: str
    period: str
    blob_path: str
    sha256: str
    row_count: int
