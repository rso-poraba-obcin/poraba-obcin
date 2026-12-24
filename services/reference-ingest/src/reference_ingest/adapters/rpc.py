"""gRPC interface (requirement 17): poraba_common/rpc/geocoding.proto."""

from __future__ import annotations

import grpc

from poraba_common.rpc import geocoding_pb2 as pb
from poraba_common.rpc import geocoding_pb2_grpc
from reference_ingest.domain import Outcome, Recipient, Source, Status
from reference_ingest.ports import RecipientRepository

MAX_RECIPIENTS = 1000

_STATUS = {
    Status.WAITING: pb.STATUS_WAITING,
    Status.LOCATED: pb.STATUS_LOCATED,
    Status.NOT_FOUND: pb.STATUS_NOT_FOUND,
    Status.UNSUPPORTED: pb.STATUS_NOT_FOUND,
}
_SOURCE = {
    Source.REGISTER: pb.SOURCE_REGISTER,
    Source.GEOAPIFY: pb.SOURCE_GEOAPIFY,
}


def to_message(outcome: Outcome | None) -> pb.Location:
    if outcome is None:
        return pb.Location(status=pb.STATUS_UNKNOWN)
    if (at := outcome.location) is None:
        return pb.Location(status=_STATUS[outcome.status])
    return pb.Location(
        status=_STATUS[outcome.status],
        latitude=at.latitude,
        longitude=at.longitude,
        source=_SOURCE[at.source],
        is_approximate=at.is_approximate,
    )


class GeocodingServicer(geocoding_pb2_grpc.GeocodingServicer):
    def __init__(self, repo: RecipientRepository) -> None:
        self.repo = repo

    async def Locate(
        self, request: pb.LocateRequest, call: grpc.aio.ServicerContext
    ) -> pb.LocateResponse:
        wanted = [Recipient(r.name, r.address) for r in request.recipients]
        if len(wanted) > MAX_RECIPIENTS:
            await call.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                f"at most {MAX_RECIPIENTS} recipients per call, got {len(wanted)}",
            )
        found = await self.repo.locate(list(dict.fromkeys(wanted))) if wanted else {}
        return pb.LocateResponse(locations=[to_message(found.get(r)) for r in wanted])
