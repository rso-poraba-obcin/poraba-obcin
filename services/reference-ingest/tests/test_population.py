from datetime import UTC, date, datetime, timedelta

import grpc
import httpx
import pytest

from poraba_common.rpc import create_server, population_pb2_grpc
from poraba_common.rpc import population_pb2 as pb
from reference_ingest.adapters.rpc import PopulationServicer
from reference_ingest.adapters.surs import SursPopulation, parse
from reference_ingest.config import Settings
from reference_ingest.domain import PopulationCount, PopulationState
from reference_ingest.population import IncompletePopulation, RefreshPopulation

# The answer of SURS cut down to two municipalities and two half-years.
TABLE = {
    "id": ["OBČINE", "MERITVE", "POLLETJE"],
    "size": [3, 2, 2],
    "dimension": {
        "OBČINE": {"category": {"index": {"0": 0, "061": 1, "213": 2}}},
        "MERITVE": {"category": {"index": {"1": 0, "2": 1}}},
        "POLLETJE": {"category": {"index": {"2014H2": 0, "2026H1": 1}}},
    },
    "value": [2061000, 2135107, 20273, 20273, 280000, 299635, 275, 275, None, 3300, None, 8],
}


def test_the_table_is_read_by_its_dimensions():
    assert parse(TABLE) == [
        PopulationCount("061", date(2014, 7, 1), 280000, 275),
        PopulationCount("061", date(2026, 1, 1), 299635, 275),
        PopulationCount("213", date(2026, 1, 1), 3300, 8),  # did not exist in 2014
    ]


async def test_one_request_with_a_retry():
    requests = []

    def answer(request):
        requests.append(request)
        return httpx.Response(503) if len(requests) == 1 else httpx.Response(200, json=TABLE)

    settings = Settings(
        database_url="postgresql+asyncpg://x/x", blob_connection_string="x", _env_file=None
    )
    surs = SursPopulation(settings, httpx.MockTransport(answer))
    assert len(await surs.fetch()) == 3 and len(requests) == 2
    await surs.close()


class Repo:
    def __init__(self):
        self.counts, self.loaded_at = [], None

    async def replace(self, counts, loaded_at):
        self.counts, self.loaded_at = counts, loaded_at

    async def state(self):
        if not self.counts:
            return None
        newest = max(c.counted_on for c in self.counts)
        now = [c for c in self.counts if c.counted_on == newest]
        return PopulationState(newest, len(now), sum(c.residents for c in now), self.loaded_at)

    async def yearly(self, since):
        found = {}
        for c in self.counts:
            if c.counted_on.year >= since:
                found.setdefault(c.counted_on, []).append(c)
        return found


class Source:
    def __init__(self, counts):
        self.counts, self.calls = counts, 0

    async def fetch(self):
        self.calls += 1
        return self.counts


async def test_surs_is_only_asked_when_the_numbers_are_old():
    repo, source = Repo(), Source(parse(TABLE))
    refresh = RefreshPopulation(source, repo, ["061", "213"], max_age=timedelta(days=7))
    assert timedelta(days=6) < await refresh.next_wait() <= timedelta(days=7)
    await refresh.next_wait()
    assert source.calls == 1 and (await repo.state()).residents == 302935
    repo.loaded_at = datetime.now(UTC) - timedelta(days=8)
    await refresh.next_wait()
    assert source.calls == 2


async def test_an_incomplete_answer_does_not_replace_the_old_numbers():
    repo = Repo()
    refresh = RefreshPopulation(
        Source(parse(TABLE)), repo, ["061", "213", "001"], max_age=timedelta(days=7)
    )
    with pytest.raises(IncompletePopulation, match="001"):
        await refresh()
    assert repo.counts == []


async def test_grpc_lists_the_years_and_is_unavailable_without_numbers():
    repo = Repo()
    server = await create_server("test", "127.0.0.1:0")
    population_pb2_grpc.add_PopulationServicer_to_server(PopulationServicer(repo), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
        stub = population_pb2_grpc.PopulationStub(channel)
        with pytest.raises(grpc.aio.AioRpcError) as error:
            await stub.ListPopulation(pb.ListPopulationRequest())
        repo.counts = parse(TABLE)
        answer = await stub.ListPopulation(pb.ListPopulationRequest())
    await server.stop(None)
    assert error.value.code() is grpc.StatusCode.UNAVAILABLE
    (year,) = answer.years  # 2014 is before the payments
    assert (year.year, year.counted_on) == (2026, "2026-01-01")
    assert [(m.sifra, m.residents) for m in year.municipalities] == [("061", 299635), ("213", 3300)]
