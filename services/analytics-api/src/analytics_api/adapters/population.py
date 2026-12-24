"""gRPC client of reference-ingest (requirement 17): how many people live where."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable

import grpc

from analytics_api.domain import Residents
from poraba_common import context
from poraba_common.logs import get_logger
from poraba_common.rpc import population_pb2 as pb
from poraba_common.rpc import population_pb2_grpc

log = get_logger(__name__)

ByMunicipality = dict[str, Residents]


class GrpcPopulation:
    """All years are kept in memory and read again in the background.

    No request ever waits for reference-ingest. While it does not answer, the old numbers are
    used; without any, the pages work without residents. `on_changed` is called when the numbers
    are new, because finished responses contain them.
    """

    def __init__(
        self,
        address: str,
        *,
        on_changed: Callable[[], None],
        timeout: float = 2.0,
        max_age: float = 3600,
        retry_after: float = 10,
    ) -> None:
        self.channel = grpc.aio.insecure_channel(
            address, options=[("grpc.max_reconnect_backoff_ms", 5000)]
        )
        self.stub = population_pb2_grpc.PopulationStub(self.channel)
        self.on_changed, self.timeout = on_changed, timeout
        self.max_age, self.retry_after = max_age, retry_after
        self._years: dict[int, ByMunicipality] = {}
        self._task: asyncio.Task | None = None

    def of_year(self, year: int) -> ByMunicipality:
        """Residents by municipality code; empty if they are not known."""
        # A year that has just begun has no numbers yet: use the last ones.
        usable = [y for y in self._years if y <= year]
        return self._years[max(usable)] if usable else {}

    async def refresh(self) -> bool:
        """Read the numbers. False if reference-ingest did not answer."""
        metadata = [(k.lower(), v) for k, v in context.outgoing_headers().items()]
        try:
            answer = await self.stub.ListPopulation(
                pb.ListPopulationRequest(), timeout=self.timeout, metadata=metadata
            )
        except grpc.RpcError as exc:
            effect = "old numbers" if self._years else "no residents"
            log.warning("population.unavailable", error=str(exc.code()), effect=effect)
            return False
        years = {
            y.year: {m.sifra: Residents(m.residents, m.area_km2) for m in y.municipalities}
            for y in answer.years
        }
        if years != self._years:
            self._years = years
            self.on_changed()
            log.info("population.changed", years=len(years))
        return True

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="read-population")

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        await self.channel.close()

    async def _run(self) -> None:
        while True:
            with context.bound():
                answered = await self.refresh()
            await asyncio.sleep(self.max_age if answered else self.retry_after)
