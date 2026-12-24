from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from poraba_common.events import Envelope, TransactionsMonthReplaced
from poraba_common.logs import get_logger

log = get_logger(__name__)


class MonthWriter(Protocol):
    async def apply_month(self, envelope: Envelope[TransactionsMonthReplaced]) -> bool: ...


class ConstructionCounter(Protocol):
    async def count_construction(self) -> int: ...


class ApplyMonthReplaced:
    """transactions.month.replaced -> replace that municipality-month in the read model.

    Idempotent and order-tolerant: applying the same event twice gives the same state, and
    an older event arriving after a newer one is ignored (checked by event time).
    """

    def __init__(self, writer: MonthWriter) -> None:
        self.writer = writer

    async def __call__(self, envelope: Envelope[TransactionsMonthReplaced]) -> bool:
        applied = await self.writer.apply_month(envelope)
        p = envelope.payload
        if applied:
            log.info(
                "month.applied",
                obcina=p.obcina,
                period=p.period,
                payments=p.payment_count,
                recipients=len(p.recipients),
            )
        else:
            log.info(
                "month.stale_skipped",
                obcina=p.obcina,
                period=p.period,
                event_id=str(envelope.event_id),
            )
        return applied


class CountConstruction:
    """After the start: count payments to builders again in months that used another rule.

    Runs in the background, the service answers meanwhile. Usually there is nothing to do.
    """

    RETRY_SECONDS = 60

    def __init__(
        self, repo: ConstructionCounter, on_changed: Callable[[], Awaitable[None]]
    ) -> None:
        self.repo, self.on_changed = repo, on_changed

    async def __call__(self) -> None:
        while True:
            try:
                if months := await self.repo.count_construction():
                    log.info("construction.counted", months=months)
                    await self.on_changed()
                return
            except Exception:  # e.g. the database is down
                log.exception("construction.failed")
                await asyncio.sleep(self.RETRY_SECONDS)
