"""The population client against a real gRPC server in the same process."""

import asyncio

import grpc
import pytest

from analytics_api.adapters.population import GrpcPopulation
from analytics_api.domain import Residents
from poraba_common.rpc import population_pb2 as pb
from poraba_common.rpc import population_pb2_grpc


class Servicer(population_pb2_grpc.PopulationServicer):
    def __init__(self):
        self.calls, self.is_down = 0, False
        self.refused_often = asyncio.Event()

    async def ListPopulation(self, request, call):
        self.calls += 1
        if self.is_down:
            if self.calls >= 3:
                self.refused_often.set()
            await call.abort(grpc.StatusCode.UNAVAILABLE, "test")
        return pb.ListPopulationResponse(
            years=[
                pb.PopulationYear(
                    year=year,
                    municipalities=[
                        pb.MunicipalityPopulation(sifra="061", residents=year * 100, area_km2=275)
                    ],
                )
                for year in (2025, 2026)
            ]
        )


@pytest.fixture
async def rpc():
    server, servicer = grpc.aio.server(), Servicer()
    population_pb2_grpc.add_PopulationServicer_to_server(servicer, server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    changes = []
    client = GrpcPopulation(
        f"127.0.0.1:{port}", on_changed=lambda: changes.append(1), max_age=60, retry_after=0.01
    )
    yield client, servicer, changes
    await client.close()
    await server.stop(None)


async def test_every_year_has_the_latest_known_numbers(rpc):
    client, _, changes = rpc
    assert await client.refresh() and await client.refresh()
    assert client.of_year(2025) == {"061": Residents(202_500, 275)}
    assert client.of_year(2027)["061"].residents == 202_600  # not published yet
    assert client.of_year(2024) == {}
    assert len(changes) == 1  # the same numbers again do not clear the response cache


async def test_an_outage_keeps_the_old_numbers(rpc):
    client, servicer, changes = rpc
    await client.refresh()
    servicer.is_down = True
    assert not await client.refresh()
    assert client.of_year(2025)["061"].residents == 202_500 and len(changes) == 1


async def test_numbers_arrive_by_themselves_after_an_outage_at_the_start(rpc):
    client, servicer, _ = rpc
    arrived = asyncio.Event()
    client.on_changed = arrived.set
    servicer.is_down = True
    client.start()
    await asyncio.wait_for(servicer.refused_often.wait(), 5)
    assert client.of_year(2025) == {} and not arrived.is_set()
    servicer.is_down = False
    await asyncio.wait_for(arrived.wait(), 5)
    assert client.of_year(2025)
