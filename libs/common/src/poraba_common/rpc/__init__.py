"""gRPC between services (requirement 17).

The contracts are the .proto files in this folder; scripts/generate_grpc.py writes the code.
`create_server` gives a server what `create_app` gives a REST service: the correlation id of
the caller, one log line and metrics per call, and the standard gRPC health service.
"""

from __future__ import annotations

import time

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc

from poraba_common import context
from poraba_common.logs import get_logger
from poraba_common.metrics import GRPC_LATENCY, GRPC_REQUESTS

log = get_logger(__name__)


class _Observe(grpc.aio.ServerInterceptor):
    def __init__(self, service: str) -> None:
        self.service = service

    async def intercept_service(self, continuation, details):
        handler = await continuation(details)
        if handler is None or handler.unary_unary is None or "grpc.health" in details.method:
            return handler
        method = details.method.lstrip("/")

        async def observed(request, call: grpc.aio.ServicerContext):
            # gRPC writes metadata keys in lower case.
            metadata = {k.lower(): v for k, v in call.invocation_metadata() or ()}
            cid = metadata.get(context.CORRELATION_HEADER.lower())
            with context.bound(cid, metadata.get(context.TENANT_HEADER.lower())):
                start = time.perf_counter()
                code = grpc.StatusCode.OK
                try:
                    return await handler.unary_unary(request, call)
                except grpc.aio.AbortError:
                    code = call.code()
                    raise
                except Exception:
                    code = grpc.StatusCode.UNKNOWN
                    log.exception("grpc.unhandled_error", method=method)
                    raise
                finally:
                    elapsed = time.perf_counter() - start
                    name = getattr(code, "name", str(code))
                    GRPC_REQUESTS.labels(self.service, method, name).inc()
                    GRPC_LATENCY.labels(self.service, method).observe(elapsed)
                    log.info(
                        "grpc.request",
                        method=method,
                        code=name,
                        duration_ms=round(elapsed * 1000, 2),
                    )

        return grpc.unary_unary_rpc_method_handler(
            observed,
            request_deserializer=handler.request_deserializer,
            response_serializer=handler.response_serializer,
        )


async def create_server(service: str, address: str) -> grpc.aio.Server:
    """A server listening on `address`. Add the servicers, then call `start()`."""
    server = grpc.aio.server(interceptors=[_Observe(service)])
    checks = health.aio.HealthServicer()
    await checks.set("", health_pb2.HealthCheckResponse.SERVING)
    health_pb2_grpc.add_HealthServicer_to_server(checks, server)
    server.add_insecure_port(address)
    return server
