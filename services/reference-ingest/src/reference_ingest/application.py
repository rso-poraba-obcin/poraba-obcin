from __future__ import annotations

import asyncio
import contextlib
import csv
import gzip
import hashlib
import io
import zlib
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

from poraba_common import context
from poraba_common.events import Envelope, TransactionsMonthReplaced
from poraba_common.logs import get_logger
from poraba_common.resilience import CircuitOpenError
from reference_ingest.domain import (
    Outcome,
    Recipient,
    RegisterLoad,
    Status,
    is_organisation,
    match,
    place_of,
    street_key,
    street_readings,
)
from reference_ingest.metrics import GEOAPIFY_REQUESTS
from reference_ingest.ports import (
    AddressRegister,
    FileStore,
    Geocoder,
    GeocoderRejected,
    RecipientRepository,
    RecipientSource,
)

log = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- locating


class LocateRecipients:
    """Background worker: looks up what was collected, first in the register, then at Geoapify.

    All state is in the database, so after a restart it goes on where it stopped.
    """

    BATCH = 500

    def __init__(
        self,
        repo: RecipientRepository,
        register: AddressRegister,
        geocoder: Geocoder | None,
        *,
        daily_limit: int,
        enabled: bool = True,
        pause_seconds: float = 60,
    ) -> None:
        self.repo, self.register, self.geocoder = repo, register, geocoder
        self.daily_limit = daily_limit
        self.enabled = enabled
        self.pause_seconds = pause_seconds  # also how long an outage delays the next try
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None

    def wake(self) -> None:
        """There is something new to look up."""
        self._wake.set()

    def set_enabled(self, is_on: bool) -> None:
        self.enabled = is_on
        self.wake()

    def set_daily_limit(self, limit: int) -> None:
        self.daily_limit = limit
        self.wake()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="locate-recipients")

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        while True:
            self._wake.clear()
            with context.bound():  # own correlation id per round
                try:
                    await self.match_new()
                    await self.ask_geocoder()
                except Exception:  # e.g. the database is down; try again later
                    log.exception("locate.round_failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.pause_seconds)

    async def match_new(self) -> int:
        """Look up new recipients in the register. Without a register they wait for one."""
        if await self.register.latest() is None:
            return 0
        total = 0
        while batch := await self.repo.next_unmatched(self.BATCH):
            places = {u.recipient: place_of(u.recipient) for u in batch}
            keys = {
                (street, place.number)
                for recipient, place in places.items()
                if place
                for street in street_readings(recipient.address, place)
            }
            by_key: dict[tuple[str, int], list] = {}
            for point in await self.register.find(sorted(keys)):
                by_key.setdefault((point.street, point.number), []).append(point)

            outcomes = []
            for u in batch:
                place = places[u.recipient]
                if place is None:
                    outcomes.append((u.recipient, Outcome(Status.UNSUPPORTED)))
                    continue
                points = [
                    point
                    for street in street_readings(u.recipient.address, place)
                    for point in by_key.get((street, place.number), ())
                ]
                outcome = match(u.recipient, place, points, u.known_postcodes)
                if outcome.status is Status.WAITING and u.was_asked:
                    outcome = Outcome(Status.NOT_FOUND)
                outcomes.append((u.recipient, outcome))
            await self.repo.save(outcomes)
            total += len(batch)
        if total:
            log.info("locate.register_matched", recipients=total)
        return total

    async def ask_geocoder(self) -> int:
        """Ask about places the register does not have, up to the daily limit."""
        if self.geocoder is None:
            return 0
        asked = 0
        while self.enabled and await self.repo.requests_on(_now().date()) < self.daily_limit:
            waiting = await self.repo.next_waiting()
            if waiting is None:
                break
            recipient, place = waiting
            await self.repo.count_request(_now().date())
            try:
                outcome = await self.geocoder.locate(recipient, place)
            except CircuitOpenError as exc:
                log.warning("geoapify.unavailable", error=str(exc))
                break
            except GeocoderRejected as exc:
                GEOAPIFY_REQUESTS.labels("failed").inc()
                log.error("geoapify.rejected", error=str(exc))
                break
            except Exception as exc:
                GEOAPIFY_REQUESTS.labels("failed").inc()
                log.warning("geoapify.failed", error=f"{type(exc).__name__}: {exc}")
                break
            await self.repo.save_answer(place, outcome)
            GEOAPIFY_REQUESTS.labels(outcome.status.value).inc()
            asked += 1
        if asked:
            log.info("locate.geoapify_asked", places=asked)
        return asked


# --------------------------------------------------------------------------- collecting


class CollectRecipients:
    """Remember the organisations among recipients. Individuals are not stored at all."""

    def __init__(self, repo: RecipientRepository, worker: LocateRecipients) -> None:
        self.repo, self.worker = repo, worker

    async def __call__(self, recipients: Iterable[Recipient]) -> int:
        wanted = list(dict.fromkeys(r for r in recipients if r.address and is_organisation(r.name)))
        added = await self.repo.add(wanted) if wanted else 0
        if added:
            self.worker.wake()
        return added


class HandleMonthReplaced:
    """transactions.month.replaced -> collect the recipients of the month. Idempotent."""

    def __init__(self, collect: CollectRecipients) -> None:
        self.collect = collect

    async def __call__(self, envelope: Envelope[TransactionsMonthReplaced]) -> None:
        p = envelope.payload
        added = await self.collect(Recipient(r.name, r.address) for r in p.recipients)
        log.info("recipients.collected", obcina=p.obcina, period=p.period, new=added)


class ImportState(StrEnum):
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


class ImportAlreadyRunning(Exception):
    pass


@dataclass
class ImportJob:
    total: int
    started_at: datetime
    state: ImportState = ImportState.RUNNING
    done: int = 0
    new_recipients: int = 0
    error: str | None = None
    finished_at: datetime | None = None


class ImportRecipients:
    """Collect the recipients of all months analytics-api has, municipality by municipality.

    Needed once: NATS keeps events for 30 days, so older months never arrive as events. What is
    already collected stays as it is, so a failed import is simply started again.
    """

    def __init__(
        self, source: RecipientSource, collect: CollectRecipients, codes: list[str]
    ) -> None:
        self.source, self.collect, self.codes = source, collect, codes
        self.job: ImportJob | None = None
        self._task: asyncio.Task | None = None

    def start(self) -> ImportJob:
        if self.job and self.job.state is ImportState.RUNNING:
            raise ImportAlreadyRunning("an import is still running")
        self.job = ImportJob(total=len(self.codes), started_at=_now())
        self._task = asyncio.create_task(self._run(self.job), name="import-recipients")
        return self.job

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self, job: ImportJob) -> None:
        log.info("import.started", municipalities=job.total)
        try:
            for sifra in self.codes:
                job.new_recipients += await self.collect(await self.source.recipients(sifra))
                job.done += 1
            job.state = ImportState.FINISHED
        except asyncio.CancelledError:
            job.state, job.error = ImportState.FAILED, "the service was stopped"
            raise
        except Exception as exc:
            job.state, job.error = ImportState.FAILED, f"{type(exc).__name__}: {exc}"
        finally:
            job.finished_at = _now()
            log.info(
                "import.finished",
                state=job.state.value,
                done=job.done,
                new=job.new_recipients,
                error=job.error,
            )


# --------------------------------------------------------------------------- register

_COLUMNS = ["postcode", "post", "street", "number", "suffix", "latitude", "longitude"]


class InvalidRegister(Exception):
    pass


async def _register_rows(data: bytes) -> AsyncIterator[tuple]:
    try:
        with gzip.open(io.BytesIO(data), "rt", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            if (header := next(reader, None)) != _COLUMNS:
                raise InvalidRegister(f"expected the columns {_COLUMNS}, got {header}")
            keys: dict[str, str] = {}
            for i, (postcode, post, street, number, suffix, lat, lon) in enumerate(reader):
                if street not in keys:
                    keys[street] = street_key(street)
                yield postcode, post, keys[street], int(number), suffix, float(lat), float(lon)
                if i % 2000 == 0:
                    await asyncio.sleep(0)  # health checks are answered meanwhile
    except (OSError, EOFError, UnicodeDecodeError, ValueError, zlib.error) as exc:
        raise InvalidRegister(f"{type(exc).__name__}: {exc}") from exc


class LoadRegister:
    """Archive a register file, replace the register with it and match everything again."""

    def __init__(
        self,
        store: FileStore,
        register: AddressRegister,
        repo: RecipientRepository,
        worker: LocateRecipients,
        *,
        min_rows: int = 500_000,
    ) -> None:
        self.store, self.register, self.repo, self.worker = store, register, repo, worker
        self.min_rows = min_rows  # fewer: the file was cut off

    async def __call__(self, data: bytes, source_date: date) -> RegisterLoad:
        sha256 = hashlib.sha256(data).hexdigest()
        rows = 0

        async def counted() -> AsyncIterator[tuple]:
            nonlocal rows
            async for row in _register_rows(data):
                rows += 1
                yield row
            if rows < self.min_rows:
                raise InvalidRegister(f"only {rows} addresses, expected at least {self.min_rows}")

        path = f"address-register/{source_date}/{sha256[:16]}.csv.gz"
        await self.store.put(path, data)
        load = RegisterLoad(sha256, path, source_date, 0, _now())
        load = RegisterLoad(
            sha256, path, source_date, await self.register.replace(counted(), load), load.loaded_at
        )
        await self.repo.match_all_again()
        self.worker.wake()
        log.info("register.loaded", rows=load.row_count, source_date=str(source_date))
        return load
