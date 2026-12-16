"""FastAPI application factory shared by all services.

Wires the cross-cutting concerns so service code only adds its own routers:
- JSON logging + one log line per request
- correlation id and tenant context (X-Correlation-ID / X-Tenant-ID headers)
- Prometheus /metrics and request metrics
- /health/live and /health/ready
- RFC 7807 problem+json errors, documented in OpenAPI (requirement 5)
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from poraba_common import context
from poraba_common.config import ServiceSettings
from poraba_common.health import HealthRegistry
from poraba_common.logs import configure_logging, get_logger
from poraba_common.metrics import HTTP_LATENCY, HTTP_REQUESTS

API_PREFIX = "/api/v1"
_UNTRACKED = ("/metrics", "/health")

log = get_logger(__name__)


class Problem(BaseModel):
    """RFC 7807 error body returned by every endpoint on failure."""

    type: str = Field("about:blank", examples=["about:blank"])
    title: str = Field(examples=["Not Found"])
    status: int = Field(examples=[404])
    detail: str | None = Field(None, examples=["Fetch 42 does not exist"])
    instance: str | None = Field(None, examples=["/api/v1/fetches/42"])
    correlation_id: str | None = Field(None, examples=["4f1c2b0e9a8d4c3b"])
    errors: list[dict[str, Any]] | None = None


def problem_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    """Use in route decorators: `responses=problem_responses(404, 409)`."""
    return {code: {"model": Problem, "content": {"application/problem+json": {}}} for code in codes}


class AppError(Exception):
    """Raise from application code to return a problem+json response."""

    def __init__(self, status: int, title: str, detail: str | None = None) -> None:
        super().__init__(detail or title)
        self.status, self.title, self.detail = status, title, detail


Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(
    settings: ServiceSettings,
    *,
    title: str,
    description: str,
    version: str = "0.1.0",
    lifespan: Lifespan | None = None,
    openapi_tags: list[dict[str, str]] | None = None,
) -> tuple[FastAPI, HealthRegistry]:
    configure_logging(settings.service_name, settings.log_level, settings.log_json)
    health = HealthRegistry(settings.service_name, version, settings.readiness_timeout_seconds)

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("service.starting", settings=settings.safe_dump())
        if lifespan is None:
            yield
        else:
            async with lifespan(app):
                yield
        log.info("service.stopped")

    app = FastAPI(
        title=title,
        description=description,
        version=version,
        lifespan=_lifespan,
        openapi_tags=[
            *(openapi_tags or []),
            {"name": "health", "description": "Liveness/readiness"},
        ],
        responses=problem_responses(500),
    )
    app.state.settings = settings
    app.state.health = health
    app.include_router(health.router())
    app.mount("/metrics", make_asgi_app())
    _install_middleware(app, settings.service_name)
    _install_error_handlers(app)
    return app, health


def _install_middleware(app: FastAPI, service: str) -> None:
    @app.middleware("http")
    async def context_and_metrics(request: Request, call_next):
        cid = request.headers.get(context.CORRELATION_HEADER)
        tenant = request.headers.get(context.TENANT_HEADER)
        with context.bound(cid, tenant):
            start = time.perf_counter()
            status = 500
            try:
                response = await call_next(request)
                status = response.status_code
                response.headers[context.CORRELATION_HEADER] = context.correlation_id()
                return response
            finally:
                path = request.url.path
                if not path.startswith(_UNTRACKED):
                    route = getattr(request.scope.get("route"), "path", "unmatched")
                    elapsed = time.perf_counter() - start
                    HTTP_REQUESTS.labels(service, request.method, route, str(status)).inc()
                    HTTP_LATENCY.labels(service, request.method, route).observe(elapsed)
                    log.info(
                        "http.request",
                        method=request.method,
                        route=route,
                        path=path,
                        status=status,
                        duration_ms=round(elapsed * 1000, 2),
                    )


def _problem(
    request: Request, status: int, title: str, detail: str | None, **extra: Any
) -> JSONResponse:
    body = Problem(
        title=title,
        status=status,
        detail=detail,
        instance=request.url.path,
        correlation_id=context.correlation_id(),
        **extra,
    )
    return JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status,
        media_type="application/problem+json",
    )


def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        return _problem(request, exc.status, exc.title, exc.detail)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return _problem(request, exc.status_code, _title(exc.status_code), str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _problem(request, 422, "Validation Error", "Request is invalid", errors=errors)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("http.unhandled_error")
        return _problem(request, 500, "Internal Server Error", None)


def _title(status: int) -> str:
    from http import HTTPStatus

    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"
