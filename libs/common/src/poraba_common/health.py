"""Health checks (requirement 11).

- GET /health/live   -> 200 while the process runs (Kubernetes livenessProbe, Docker HEALTHCHECK).
- GET /health/ready  -> 200 only if every registered dependency check passes, else 503
                        (Kubernetes readinessProbe; traffic is withheld while not ready).

Services register checks for their own dependencies (database, NATS, blob storage, gRPC peers).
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
from pydantic import BaseModel

Check = Callable[[], Awaitable[None]]  # raise on failure


class CheckResult(BaseModel):
    status: Literal["up", "down"]
    duration_ms: float
    error: str | None = None


class HealthReport(BaseModel):
    status: Literal["up", "down"]
    service: str
    version: str
    checks: dict[str, CheckResult] = {}


class HealthRegistry:
    def __init__(self, service: str, version: str, timeout_seconds: float = 2.0) -> None:
        self.service = service
        self.version = version
        self.timeout = timeout_seconds
        self._checks: dict[str, Check] = {}

    def register(self, name: str, check: Check) -> None:
        self._checks[name] = check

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
        status = "up" if all(r.status == "up" for r in results.values()) else "down"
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
            responses={503: {"model": HealthReport, "description": "A dependency is down"}},
        )
        async def ready(response: Response) -> HealthReport:
            report = await self.readiness()
            if report.status != "up":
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
