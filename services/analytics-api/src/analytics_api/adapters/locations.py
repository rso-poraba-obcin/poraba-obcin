"""gRPC client of reference-ingest (requirement 17): where recipients are."""

from __future__ import annotations

from collections.abc import Sequence

import grpc

from analytics_api.domain import Location
from poraba_common import context
from poraba_common.resilience import CircuitBreaker, retry_transient
from poraba_common.rpc import geocoding_pb2 as pb
from poraba_common.rpc import geocoding_pb2_grpc

_SOURCE = {pb.SOURCE_REGISTER: "register", pb.SOURCE_GEOAPIFY: "geoapify"}


def _location(m: pb.Location) -> Location | None:
    if m.status != pb.STATUS_LOCATED:
        return None
    return Location(m.latitude, m.longitude, _SOURCE.get(m.source, "register"), m.is_approximate)


class GrpcLocations:
    def __init__(self, address: str, *, service: str, timeout: float = 2.0) -> None:
        # Without the limit gRPC waits up to two minutes before it connects again.
        self.channel = grpc.aio.insecure_channel(
            address, options=[("grpc.max_reconnect_backoff_ms", 5000)]
        )
        self.stub = geocoding_pb2_grpc.GeocodingStub(self.channel)
        self.timeout = timeout
        self.breaker = CircuitBreaker("reference-ingest", service=service, reset_timeout=10)

    # Someone is waiting for the page, so only one quick retry.
    @retry_transient(attempts=2, max_wait=0.3)
    async def locate(self, recipients: Sequence[tuple[str, str]]) -> list[Location | None]:
        """One answer per (name, address), in the same order."""
        request = pb.LocateRequest(
            recipients=[pb.Recipient(name=name, address=address) for name, address in recipients]
        )
        metadata = [(k.lower(), v) for k, v in context.outgoing_headers().items()]
        async with self.breaker:
            answer = await self.stub.Locate(request, timeout=self.timeout, metadata=metadata)
        return [_location(m) for m in answer.locations]

    async def close(self) -> None:
        await self.channel.close()
