from __future__ import annotations

import asyncio
import contextlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from poraba_common import context
from poraba_common.events import MonthFetched
from poraba_common.logs import get_logger
from poraba_common.resilience import CircuitOpenError
from tzijz_ingest.domain import Fetch, FetchStatus, MonthKey
from tzijz_ingest.metrics import BACKFILL, FETCHES
from tzijz_ingest.ports import (
    EventPublisher,
    FetchRepository,
    PaymentSource,
    RawStore,
    SourceNotFound,
)

log = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


class DownloadsPaused(Exception):
    """The feature switch `ujp_downloads_enabled` is off."""


class FetchMonth:
    """Download one (municipality, month) file and publish it if it is new or changed.

    Steps: download -> compare hash with last published -> store raw file -> record
    -> publish event -> mark published. If publishing fails the fetch stays `stored`
    and the next run publishes again (content-addressed blob path makes it idempotent).
    """

    def __init__(
        self,
        source: PaymentSource,
        store: RawStore,
        repo: FetchRepository,
        events: EventPublisher,
        *,
        enabled: asyncio.Event | None = None,
    ) -> None:
        self.source, self.store, self.repo, self.events = source, store, repo, events
        if enabled is None:
            enabled = asyncio.Event()
            enabled.set()
        self.enabled = enabled  # the feature switch: set = downloads allowed

    async def __call__(self, key: MonthKey) -> Fetch:
        if not self.enabled.is_set():
            raise DownloadsPaused("UJP downloads are switched off (ujp_downloads_enabled)")
        fetch = await self.repo.add(
            Fetch(None, key, FetchStatus.RUNNING, self.source.url_for(key), started_at=_now())
        )
        try:
            raw = await self.source.download(key)
        except SourceNotFound:
            return await self._finish(fetch, FetchStatus.NOT_FOUND)
        except Exception as exc:
            await self._finish(fetch, FetchStatus.FAILED, error=f"{type(exc).__name__}: {exc}")
            raise

        fetch.sha256, fetch.size_bytes = raw.sha256, len(raw.data)
        last = await self.repo.last_published(key)
        if last is not None and last.sha256 == raw.sha256:
            return await self._finish(fetch, FetchStatus.UNCHANGED, blob_path=last.blob_path)

        fetch.blob_path = raw.blob_path(key)
        await self.store.put(fetch.blob_path, raw.data)
        await self._finish(fetch, FetchStatus.STORED)

        await self._publish(fetch)
        return await self._finish(fetch, FetchStatus.PUBLISHED)

    async def resend(self, key: MonthKey) -> Fetch | None:
        """Announce the latest file of the month again, without downloading it.

        For an event that processing rejected or never got: downloading again would only give
        `unchanged`. It is a new event, so it is processed even if the first one was too.
        """
        fetch = await self.repo.last_published(key)
        if fetch is not None:
            await self._publish(fetch)
            log.info("fetch.resent", fetch=fetch.id, obcina=key.obcina, period=key.period)
        return fetch

    async def _publish(self, fetch: Fetch) -> None:
        await self.events.month_fetched(
            fetch.key,
            MonthFetched(
                obcina=fetch.key.obcina,
                period=fetch.key.period,
                blob_path=fetch.blob_path,
                sha256=fetch.sha256,
                size_bytes=fetch.size_bytes,
                source_url=fetch.source_url,
                fetched_at=fetch.started_at,
            ),
        )

    async def _finish(self, fetch: Fetch, status: FetchStatus, **changes) -> Fetch:
        fetch.status = status
        fetch.finished_at = _now()
        for k, v in changes.items():
            setattr(fetch, k, v)
        await self.repo.update(fetch)
        if status is not FetchStatus.STORED:  # STORED is an intermediate step
            FETCHES.labels(status.value).inc()
        log.info(
            "fetch.finished",
            obcina=fetch.key.obcina,
            period=fetch.key.period,
            status=status,
            sha256=fetch.sha256,
        )
        return fetch


# --------------------------------------------------------------------------- backfill


def months_between(period_from: str, period_to: str) -> list[str]:
    """Inclusive list of YYYY-MM periods, e.g. ('2016-11', '2017-01') -> 3 months."""
    y, m = map(int, period_from.split("-"))
    end = tuple(map(int, period_to.split("-")))
    out = []
    while (y, m) <= end:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class BackfillState(StrEnum):
    RUNNING = "running"
    FINISHED = "finished"
    CANCELLED = "cancelled"
    FAILED = "failed"  # aborted, e.g. UJP unavailable for too long


class BackfillAlreadyRunning(Exception):
    pass


@dataclass
class BackfillJob:
    id: int
    period_from: str
    period_to: str
    obcine: list[str]
    skip_published: bool
    started_at: datetime
    state: BackfillState = BackfillState.RUNNING
    paused: bool = False  # running, but downloads are switched off
    total: int = 0
    done: int = 0
    counts: Counter[str] = field(default_factory=Counter)
    failures: list[dict[str, str]] = field(default_factory=list)
    current: str | None = None
    finished_at: datetime | None = None
    error: str | None = None


class Backfill:
    """Historical ingest (PU6): fetch every (municipality, month) in a range, one by one.

    Runs as a background task inside the service, period by period so whole months
    complete first. Politeness comes from the UJP adapter's rate limiter. Months that
    are already published are skipped unless `skip_published=False`, so a stopped or
    crashed backfill is resumed by simply starting it again. While the UJP circuit
    breaker is open the job waits instead of burning through the list, and while
    downloads are switched off it pauses for as long as it takes. Job state is kept in
    memory; the durable record is the fetch log.
    """

    MAX_FAILURES_KEPT = 200

    def __init__(
        self,
        fetch_month: FetchMonth,
        repo: FetchRepository,
        *,
        breaker_wait_seconds: float,
        max_breaker_waits: int = 10,
    ) -> None:
        self.fetch_month, self.repo = fetch_month, repo
        self.breaker_wait_seconds = breaker_wait_seconds
        self.max_breaker_waits = max_breaker_waits
        self._jobs: dict[int, BackfillJob] = {}
        self._task: asyncio.Task | None = None

    @property
    def running(self) -> BackfillJob | None:
        return next((j for j in self._jobs.values() if j.state is BackfillState.RUNNING), None)

    def start(
        self, period_from: str, period_to: str, obcine: list[str], skip_published: bool = True
    ) -> BackfillJob:
        if self.running:
            raise BackfillAlreadyRunning(f"backfill {self.running.id} is still running")
        periods = months_between(period_from, period_to)
        job = BackfillJob(
            id=len(self._jobs) + 1,
            period_from=period_from,
            period_to=period_to,
            obcine=obcine,
            skip_published=skip_published,
            started_at=_now(),
            total=len(periods) * len(obcine),
        )
        self._jobs[job.id] = job
        self._task = asyncio.create_task(self._run(job, periods), name=f"backfill-{job.id}")
        return job

    def get(self, job_id: int) -> BackfillJob | None:
        return self._jobs.get(job_id)

    def list(self) -> list[BackfillJob]:
        return sorted(self._jobs.values(), key=lambda j: j.id, reverse=True)

    async def cancel(self, job_id: int) -> BackfillJob | None:
        job = self._jobs.get(job_id)
        if job and job.state is BackfillState.RUNNING and self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            if job.state is BackfillState.RUNNING:  # cancelled before the task ever ran
                job.state, job.finished_at = BackfillState.CANCELLED, _now()
        return job

    async def close(self) -> None:
        if (job := self.running) is not None:
            await self.cancel(job.id)

    def _gauges(self, job: BackfillJob) -> None:
        BACKFILL.labels("total").set(job.total)
        BACKFILL.labels("done").set(job.done)
        BACKFILL.labels("failed").set(job.counts[FetchStatus.FAILED.value])

    async def _run(self, job: BackfillJob, periods: list[str]) -> None:
        log.info(
            "backfill.started",
            job=job.id,
            months=job.total,
            period_from=job.period_from,
            period_to=job.period_to,
            municipalities=len(job.obcine),
        )
        self._gauges(job)
        try:
            for period in periods:
                for obcina in job.obcine:
                    key = MonthKey(obcina, period)
                    job.current = f"{obcina}/{period}"
                    if job.skip_published and await self.repo.last_published(key):
                        job.counts["skipped"] += 1
                    else:
                        await self._fetch_one(job, key)
                    job.done += 1
                    self._gauges(job)
                log.info(
                    "backfill.period_done",
                    job=job.id,
                    period=period,
                    done=job.done,
                    total=job.total,
                    counts=dict(job.counts),
                )
            job.state = BackfillState.FINISHED
        except asyncio.CancelledError:
            job.state = BackfillState.CANCELLED
            raise
        except Exception as exc:
            job.state = BackfillState.FAILED
            job.error = f"{type(exc).__name__}: {exc}"
            log.error("backfill.aborted", job=job.id, error=job.error)
        finally:
            job.current = None
            job.finished_at = _now()
            log.info(
                "backfill.finished",
                job=job.id,
                state=job.state.value,
                done=job.done,
                total=job.total,
                counts=dict(job.counts),
            )

    async def _wait_until_enabled(self, job: BackfillJob) -> None:
        job.paused = True
        log.info("backfill.paused", job=job.id, month=job.current)
        try:
            await self.fetch_month.enabled.wait()
        finally:
            job.paused = False
        log.info("backfill.resumed", job=job.id, month=job.current)

    async def _fetch_one(self, job: BackfillJob, key: MonthKey) -> None:
        waits = 0
        while True:
            with context.bound():  # own correlation id per month, like a separate request
                try:
                    fetch = await self.fetch_month(key)
                    job.counts[fetch.status.value] += 1
                    return
                except DownloadsPaused:
                    await self._wait_until_enabled(job)
                    continue
                except CircuitOpenError:
                    waits += 1
                    if waits > self.max_breaker_waits:
                        raise
                    log.warning(
                        "backfill.waiting_for_ujp",
                        job=job.id,
                        month=job.current,
                        wait_seconds=self.breaker_wait_seconds,
                        attempt=waits,
                    )
                except Exception as exc:
                    job.counts[FetchStatus.FAILED.value] += 1
                    if len(job.failures) < self.MAX_FAILURES_KEPT:
                        job.failures.append(
                            {
                                "obcina": key.obcina,
                                "period": key.period,
                                "error": f"{type(exc).__name__}: {exc}",
                            }
                        )
                    return
            await asyncio.sleep(self.breaker_wait_seconds)
