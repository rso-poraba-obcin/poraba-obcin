from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from poraba_common import context
from poraba_common.events import (
    Category,
    Envelope,
    MonthFetched,
    SourceFileReceived,
    TransactionsMonthReplaced,
    new_envelope,
)
from poraba_common.events.tzijz import month_stream_id
from poraba_common.logs import get_logger
from poraba_common.messaging import PermanentError
from processing.domain import ConcurrencyError, MonthStatus, StoredEvent
from processing.metrics import MONTH_DURATION, PAYMENTS, PAYMENTS_EUR
from processing.parsing import parse_payments
from processing.transactions import CategorizedPayment, categorize, summarize

log = get_logger(__name__)

# A unit-of-work step run inside the event store's transaction (e.g. replace a payment block).
TxStep = Callable[[Any], Awaitable[None]]
ReplacePayments = Callable[[str, str, list[CategorizedPayment]], TxStep]


class RawReader(Protocol):
    async def get(self, path: str) -> bytes: ...


class EventStore(Protocol):
    async def has_caused(self, causation_id, event_type: str) -> bool: ...
    async def find_caused(self, causation_id, event_type: str) -> StoredEvent | None: ...
    async def append_many(
        self, envelopes: list[Envelope], also: TxStep | None = None
    ) -> list[StoredEvent]: ...
    async def latest_sources(
        self, period_prefix: str | None = None, obcina: str | None = None
    ) -> list[MonthStatus]: ...


class Publisher(Protocol):
    async def publish(self, envelope: Envelope) -> None: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _parse(data: bytes) -> list[CategorizedPayment]:
    return categorize(parse_payments(data))


class ProcessMonth:
    """Raw file -> payments -> categories -> one transaction -> published summary.

    In ONE database transaction: append the events (optionally SourceFileReceived, always
    TransactionsMonthReplaced) and replace the month's payment block. Only after the commit
    is the summary published to NATS. If publishing fails, the caller retries and the
    stored event is published again (same event id, so JetStream drops a duplicate).
    """

    def __init__(
        self,
        raw: RawReader,
        store: EventStore,
        publisher: Publisher,
        replace_payments: ReplacePayments,
        producer: str,
    ) -> None:
        self.raw, self.store, self.publisher = raw, store, publisher
        self.replace_payments, self.producer = replace_payments, producer

    async def __call__(
        self,
        obcina: str,
        period: str,
        blob_path: str,
        sha256: str,
        *,
        caused_by: Envelope | None = None,
        record_source: bool = True,
    ) -> Envelope[TransactionsMonthReplaced]:
        started = time.perf_counter()
        stream_id = month_stream_id(obcina, period)
        data = await self.raw.get(blob_path)
        try:
            items = await asyncio.to_thread(_parse, data)
        except Exception as exc:  # same bytes, same result: trying again cannot help
            raise PermanentError(f"{blob_path}: {type(exc).__name__}: {exc}") from exc
        summary = summarize(obcina, period, sha256, items)

        envelopes: list[Envelope] = []
        if record_source:
            envelopes.append(
                new_envelope(
                    SourceFileReceived(
                        obcina=obcina,
                        period=period,
                        blob_path=blob_path,
                        sha256=sha256,
                        row_count=len(items),
                    ),
                    producer=self.producer,
                    stream_id=stream_id,
                    caused_by=caused_by,
                )
            )
        replaced = new_envelope(
            summary, producer=self.producer, stream_id=stream_id, caused_by=caused_by
        )
        envelopes.append(replaced)

        step = self.replace_payments(obcina, period, items)
        for attempt in range(1, 4):  # another writer may append to the same stream first
            try:
                await self.store.append_many(envelopes, also=step)
                break
            except ConcurrencyError:
                if attempt == 3:
                    raise
                log.warning("eventstore.conflict_retry", stream_id=stream_id, attempt=attempt)

        await self.publisher.publish(replaced)
        for cat, total in summary.totals.items():
            PAYMENTS.labels(cat.value).inc(total.count)
            PAYMENTS_EUR.labels(cat.value).inc(float(total.amount))
        MONTH_DURATION.observe(time.perf_counter() - started)
        log.info(
            "transactions.month_replaced",
            stream_id=stream_id,
            payments=summary.payment_count,
            gross=str(summary.gross_amount),
            spending=str(summary.totals[Category.SPENDING].amount),
            recipients=len(summary.recipients),
        )
        return replaced


def envelope_of(stored: StoredEvent) -> Envelope[TransactionsMonthReplaced]:
    """Rebuild the published envelope from its stored form (for republishing)."""
    meta = stored.metadata
    return Envelope[TransactionsMonthReplaced](
        event_id=stored.event_id,
        event_type=stored.event_type,
        schema_version=stored.schema_version,
        occurred_at=stored.occurred_at,
        producer=meta["producer"],
        stream_id=stored.stream_id,
        correlation_id=meta["correlation_id"],
        causation_id=meta.get("causation_id"),
        tenant_id=meta.get("tenant_id"),
        payload=TransactionsMonthReplaced.model_validate(stored.payload),
    )


class HandleMonthFetched:
    """tzijz.month.fetched -> process the file (claim check: the event only points to it).

    Idempotent: JetStream delivers at-least-once. If this event was already handled, the
    stored summary is published again instead of reprocessing (covers a crash between
    commit and publish).
    """

    def __init__(self, process: ProcessMonth, store: EventStore, publisher: Publisher) -> None:
        self.process, self.store, self.publisher = process, store, publisher

    async def __call__(self, incoming: Envelope[MonthFetched]) -> None:
        if await self.store.has_caused(incoming.event_id, SourceFileReceived.event_type):
            stored = await self.store.find_caused(
                incoming.event_id, TransactionsMonthReplaced.event_type
            )
            if stored is not None:
                await self.publisher.publish(envelope_of(stored))
                log.info("event.duplicate_republished", event_id=str(incoming.event_id))
            else:
                log.info("event.duplicate_skipped", event_id=str(incoming.event_id))
            return
        p = incoming.payload
        await self.process(p.obcina, p.period, p.blob_path, p.sha256, caused_by=incoming)


# --------------------------------------------------------------------------- reprocess


class JobState(StrEnum):
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


class ReprocessAlreadyRunning(Exception):
    pass


@dataclass
class ReprocessJob:
    id: int
    period_prefix: str | None
    obcina: str | None
    started_at: datetime
    state: JobState = JobState.RUNNING
    total: int = 0
    done: int = 0
    failed: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    finished_at: datetime | None = None


class Reprocess:
    """Re-parse already received files with the current parser and rules ("ponovna obdelava").

    Reads the latest raw file of every matching municipality-month from blob storage,
    replaces its payments and publishes a fresh `transactions.month.replaced`, so the
    read side (analytics) is rebuilt too. Nothing is downloaded from UJP again.
    """

    MAX_ERRORS_KEPT = 100

    def __init__(self, process: ProcessMonth, store: EventStore, concurrency: int = 4) -> None:
        self.process, self.store, self.concurrency = process, store, concurrency
        self._jobs: dict[int, ReprocessJob] = {}
        self._task: asyncio.Task | None = None

    @property
    def running(self) -> ReprocessJob | None:
        return next((j for j in self._jobs.values() if j.state is JobState.RUNNING), None)

    def start(self, period_prefix: str | None, obcina: str | None) -> ReprocessJob:
        if self.running:
            raise ReprocessAlreadyRunning(f"reprocess {self.running.id} is still running")
        job = ReprocessJob(len(self._jobs) + 1, period_prefix, obcina, _now())
        self._jobs[job.id] = job
        self._task = asyncio.create_task(self._run(job), name=f"reprocess-{job.id}")
        return job

    def get(self, job_id: int) -> ReprocessJob | None:
        return self._jobs.get(job_id)

    def list(self) -> list[ReprocessJob]:
        return sorted(self._jobs.values(), key=lambda j: j.id, reverse=True)

    async def close(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

    async def _run(self, job: ReprocessJob) -> None:
        try:
            sources = await self.store.latest_sources(job.period_prefix, job.obcina)
            job.total = len(sources)
            log.info("reprocess.started", job=job.id, months=job.total)
            sem = asyncio.Semaphore(self.concurrency)

            async def one(src: MonthStatus) -> None:
                async with sem:
                    with context.bound():
                        try:
                            await self.process(
                                src.obcina,
                                src.period,
                                src.blob_path,
                                src.sha256,
                                record_source=False,
                            )
                        except Exception as exc:
                            job.failed += 1
                            log.error(
                                "reprocess.month_failed",
                                obcina=src.obcina,
                                period=src.period,
                                error=str(exc),
                            )
                            if len(job.errors) < self.MAX_ERRORS_KEPT:
                                job.errors.append(
                                    {
                                        "obcina": src.obcina,
                                        "period": src.period,
                                        "error": f"{type(exc).__name__}: {exc}",
                                    }
                                )
                        finally:
                            job.done += 1

            await asyncio.gather(*(one(s) for s in sources))
            job.state = JobState.FINISHED
        except Exception as exc:
            job.state = JobState.FAILED
            job.errors.append({"error": f"{type(exc).__name__}: {exc}"})
            log.exception("reprocess.aborted", job=job.id)
        finally:
            job.finished_at = _now()
            log.info(
                "reprocess.finished",
                job=job.id,
                state=job.state.value,
                done=job.done,
                failed=job.failed,
            )
