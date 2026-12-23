"""Health checks (requirement 11).

- GET /health/live   -> 200 while the process runs (Kubernetes livenessProbe, Docker HEALTHCHECK).
- GET /health/ready  -> 200 only if every critical dependency check passes, else 503
                        (Kubernetes readinessProbe; traffic is withheld while not ready).

Services register checks for their own dependencies (database, NATS, blob storage, gRPC peers).
A dependency the service can answer requests without is registered with `critical=False`: while
it is down the status is `degraded`, but traffic keeps coming.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
import urllib.request
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

Check = Callable[[], Awaitable[None]]  # raise on failure


_DOWN = {
    "status": "down",
    "service": "processing",
    "version": "0.1.0",
    "checks": {
        "database": {"status": "down", "duration_ms": 2000.41, "error": "TimeoutError"},
        "nats": {"status": "up", "duration_ms": 0.05, "error": None},
    },
}


class CheckResult(BaseModel):
    status: Literal["up", "down"] = Field(description="Result of the check", examples=["up"])
    duration_ms: float = Field(description="How long the check took", examples=[10.32])
    error: str | None = Field(None, description="Reason, if the check failed", examples=[None])


class HealthReport(BaseModel):
    status: Literal["up", "degraded", "down"] = Field(
        description="`up`: every check is up. `degraded`: only a dependency that requests can do "
        "without is down. `down`: requests cannot be answered.",
        examples=["up"],
    )
    service: str = Field(description="Name of the service", examples=["processing"])
    version: str = Field(description="Version of the service", examples=["0.1.0"])
    checks: dict[str, CheckResult] = Field(
        {},
        description="Dependencies by name; empty for the liveness probe",
        examples=[{"database": {"status": "up", "duration_ms": 10.32, "error": None}}],
    )


class HealthRegistry:
    def __init__(self, service: str, version: str, timeout_seconds: float = 2.0) -> None:
        self.service = service
        self.version = version
        self.timeout = timeout_seconds
        self._checks: dict[str, Check] = {}
        self._optional: set[str] = set()

    def register(self, name: str, check: Check, *, critical: bool = True) -> None:
        self._checks[name] = check
        if not critical:
            self._optional.add(name)

    async def _run(self, name: str, check: Check) -> tuple[str, CheckResult]:
        start = time.perf_counter()
        try:
            await asyncio.wait_for(check(), timeout=self.timeout)
            return name, CheckResult(status="up", duration_ms=_ms(start))
        except Exception as exc:
            msg = str(exc) or type(exc).__name__
            return name, CheckResult(status="down", duration_ms=_ms(start), error=msg)

    async def readiness(self) -> HealthReport:
        results = dict(await asyncio.gather(*(self._run(n, c) for n, c in self._checks.items())))
        failed = {name for name, r in results.items() if r.status == "down"}
        if failed - self._optional:
            status = "down"
        elif failed:
            status = "degraded"
        else:
            status = "up"
        return HealthReport(
            status=status, service=self.service, version=self.version, checks=results
        )

    def router(self) -> APIRouter:
        router = APIRouter(prefix="/health", tags=["health"])

        @router.get("/live", response_model=HealthReport, summary="Liveness probe")
        async def live() -> HealthReport:
            return HealthReport(status="up", service=self.service, version=self.version)

        @router.get(
            "/ready",
            response_model=HealthReport,
            summary="Readiness probe",
            responses={
                503: {
                    "model": HealthReport,
                    "description": "A critical dependency is down",
                    "content": {"application/json": {"example": _DOWN}},
                }
            },
        )
        async def ready(response: Response) -> HealthReport:
            report = await self.readiness()
            if report.status == "down":
                response.status_code = 503
            return report

        return router


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def cli() -> None:
    """`poraba-healthcheck` - used by the Docker HEALTHCHECK in the base image."""
    path = sys.argv[1] if len(sys.argv) > 1 else "/health/live"
    port = os.environ.get("HTTP_PORT", "8000")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=3) as r:
            sys.exit(0 if r.status == 200 else 1)
    except Exception:
        sys.exit(1)
