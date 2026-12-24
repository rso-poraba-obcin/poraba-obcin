"""Use case: keep the population of the municipalities up to date."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta

from poraba_common import context
from poraba_common.logs import get_logger
from reference_ingest.domain import PopulationCount, PopulationState
from reference_ingest.ports import PopulationRepository, PopulationSource

log = get_logger(__name__)


class IncompletePopulation(Exception):
    """The answer of SURS does not have every municipality."""


class RefreshPopulation:
    """Asks SURS at the start if the numbers are missing or old, then again and again.

    When SURS does not answer, the old numbers stay and the next try comes soon.
    """

    def __init__(
        self,
        source: PopulationSource,
        repo: PopulationRepository,
        codes: Collection[str],
        *,
        max_age: timedelta,
        retry_after: timedelta = timedelta(minutes=5),
    ) -> None:
        self.source, self.repo, self.codes = source, repo, set(codes)
        self.max_age, self.retry_after = max_age, retry_after
        self._task: asyncio.Task | None = None

    async def __call__(self) -> PopulationState:
        counts = await self.source.fetch()
        self._check(counts)
        await self.repo.replace(counts, datetime.now(UTC))
        state = await self.repo.state()
        assert state is not None
        log.info("population.loaded", counted_on=str(state.counted_on), residents=state.residents)
        return state

    def _check(self, counts: Sequence[PopulationCount]) -> None:
        newest = max((c.counted_on for c in counts), default=None)
        missing = self.codes - {c.sifra for c in counts if c.counted_on == newest}
        if missing:
            raise IncompletePopulation(f"SURS has no numbers for {sorted(missing)[:5]}")

    async def next_wait(self) -> timedelta:
        """Refresh if it is time to. Returns how long to wait until the next look."""
        state = await self.repo.state()
        if state is None or datetime.now(UTC) - state.loaded_at >= self.max_age:
            state = await self()
        return max(self.max_age - (datetime.now(UTC) - state.loaded_at), timedelta(0))

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="refresh-population")

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        while True:
            with context.bound():
                try:
                    wait = await self.next_wait()
                except Exception as exc:
                    log.warning("population.refresh_failed", error=f"{type(exc).__name__}: {exc}")
                    wait = self.retry_after
            await asyncio.sleep(wait.total_seconds())
