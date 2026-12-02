"""Event contracts shared between services (requirements 12 and 18).

Every message on NATS is an `Envelope[Payload]`. Payload classes declare their
`event_type` (also used as the NATS subject) and `schema_version`. Breaking
changes get a new version and a new class; consumers must tolerate unknown fields.
"""

from poraba_common.events.envelope import Envelope, EventPayload, new_envelope
from poraba_common.events.processing import (
    Category,
    CategoryTotal,
    RecipientTotal,
    SourceFileReceived,
    TransactionsMonthReplaced,
)
from poraba_common.events.tzijz import MonthFetched

__all__ = [
    "Category",
    "CategoryTotal",
    "Envelope",
    "EventPayload",
    "MonthFetched",
    "RecipientTotal",
    "SourceFileReceived",
    "TransactionsMonthReplaced",
    "new_envelope",
]
