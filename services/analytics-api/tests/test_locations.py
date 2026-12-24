"""The gRPC client against a real server in the same process."""

import grpc
import pytest

from analytics_api.adapters.locations import GrpcLocations
from analytics_api.domain import Location
from poraba_common import context
from poraba_common.resilience import CircuitOpenError, State
from poraba_common.rpc import geocoding_pb2 as pb
from poraba_common.rpc import geocoding_pb2_grpc


class Servicer(geocoding_pb2_grpc.GeocodingServicer):
    def __init__(self) -> None:
        self.failures: list[grpc.StatusCode] = []
        self.calls = 0
        self.metadata: dict[str, str] = {}

    async def Locate(self, request, call):
        self.calls += 1
        self.metadata = dict(call.invocation_metadata())
        if self.failures:
            await call.abort(self.failures.pop(0), "test")
        known = pb.Location(
            status=pb.STATUS_LOCATED,
            latitude=46.05,
            longitude=14.5,
            source=pb.SOURCE_GEOAPIFY,
            is_approximate=True,
        )
        other = pb.Location(status=pb.STATUS_WAITING)
        return pb.LocateResponse(
            locations=[known if r.name == "NLB D.D." else other for r in request.recipients]
        )


@pytest.fixture
async def rpc():
    server, servicer = grpc.aio.server(), Servicer()
    geocoding_pb2_grpc.add_GeocodingServicer_to_server(servicer, server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    client = GrpcLocations(f"127.0.0.1:{port}", service="test")
    yield client, servicer, server
    await client.close()
    await server.stop(None)


ASK = [("NEW D.O.O.", "Y 1"), ("NLB D.D.", "TRG REPUBLIKE 2")]


async def test_answers_keep_the_order_and_the_correlation_id(rpc):
    client, servicer, _ = rpc
    with context.bound("abc", None):
        found = await client.locate(ASK)
    assert found == [None, Location(46.05, 14.5, "geoapify", True)]
    assert servicer.metadata["x-correlation-id"] == "abc"


async def test_one_retry_for_a_short_outage_none_for_a_wrong_request(rpc):
    client, servicer, _ = rpc
    servicer.failures = [grpc.StatusCode.UNAVAILABLE]
    assert (await client.locate(ASK))[1] is not None
    assert servicer.calls == 2
    servicer.failures = [grpc.StatusCode.INVALID_ARGUMENT]
    with pytest.raises(grpc.RpcError):
        await client.locate(ASK)
    assert servicer.calls == 3
    assert client.breaker.state is State.CLOSED


async def test_breaker_opens_when_the_service_is_gone(rpc):
    client, _, server = rpc
    await server.stop(None)
    for _ in range(3):
        with pytest.raises((grpc.RpcError, CircuitOpenError)):
            await client.locate(ASK)
    assert client.breaker.state is State.OPEN
    with pytest.raises(CircuitOpenError):
        await client.locate(ASK)
