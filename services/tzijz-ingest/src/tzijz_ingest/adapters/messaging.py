from __future__ import annotations

from poraba_common.events import MonthFetched, new_envelope
from poraba_common.events.tzijz import month_stream_id
from poraba_common.messaging import EventBus
from tzijz_ingest.domain import MonthKey


class NatsEventPublisher:
    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    async def month_fetched(self, key: MonthKey, payload: MonthFetched) -> None:
        envelope = new_envelope(
            payload, producer=self.bus.service, stream_id=month_stream_id(key.obcina, key.period)
        )
        await self.bus.publish(envelope)
