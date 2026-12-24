"""Fault tolerance: retry with backoff + circuit breaker (requirement 13).

Typical use around an outbound dependency (UJP, gRPC peer):

    breaker = CircuitBreaker("ujp", service="tzijz-ingest", failure_threshold=5, reset_timeout=30)

    @retry_transient(attempts=4)
    async def fetch(...):
        async with breaker:
            ...

Retries absorb short glitches; when failures persist the breaker opens and calls fail
fast with `CircuitOpenError` instead of piling up on a dead dependency. After
`reset_timeout` one trial call is let through (half-open); success closes the breaker.
"""

from __future__ import annotations

import asyncio
import time
from enum import IntEnum
from types import TracebackType

import grpc
import httpx
from tenacity import (
    AsyncRetrying,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from poraba_common.logs import get_logger
from poraba_common.metrics import BREAKER_STATE

log = get_logger(__name__)

# gRPC answers that say something about the state of the other service, not about the request.
_GRPC_TRANSIENT = {
    grpc.StatusCode.UNAVAILABLE,
    grpc.StatusCode.DEADLINE_EXCEEDED,
    grpc.StatusCode.RESOURCE_EXHAUSTED,
}


class CircuitOpenError(RuntimeError):
    pass


class State(IntEnum):
    CLOSED = 0
    HALF_OPEN = 1
    OPEN = 2


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        service: str,
        failure_threshold: int = 5,
        reset_timeout: float = 30.0,
        clock=time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._clock = clock
        self._failures = 0
        self._opened_at = 0.0
        self._state = State.CLOSED
        self._gauge = BREAKER_STATE.labels(service, name)
        self._gauge.set(State.CLOSED)

    @property
    def state(self) -> State:
        if self._state is State.OPEN and self._clock() - self._opened_at >= self.reset_timeout:
            self._set(State.HALF_OPEN)
        return self._state

    def _set(self, state: State) -> None:
        if state is not self._state:
            log.warning("circuit_breaker.state_changed", breaker=self.name, state=state.name)
        self._state = state
        self._gauge.set(state)

    async def __aenter__(self) -> CircuitBreaker:
        if self.state is State.OPEN:
            raise CircuitOpenError(f"circuit '{self.name}' is open")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if exc_type is None:
            self._failures = 0
            self._set(State.CLOSED)
        elif self._counts_as_failure(exc):
            self._failures += 1
            if self._state is State.HALF_OPEN or self._failures >= self.failure_threshold:
                self._opened_at = self._clock()
                self._set(State.OPEN)
        return False

    @staticmethod
    def _counts_as_failure(exc: BaseException | None) -> bool:
        # 4xx responses are the caller's fault, not the dependency's.
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code >= 500 or exc.response.status_code == 429
        if isinstance(exc, grpc.RpcError):
            return exc.code() is not grpc.StatusCode.INVALID_ARGUMENT
        return True


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, CircuitOpenError):
        return False
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500 or exc.response.status_code == 429
    if isinstance(exc, grpc.RpcError):
        return exc.code() in _GRPC_TRANSIENT
    return isinstance(exc, httpx.TransportError | TimeoutError | ConnectionError)


def retry_transient(attempts: int = 4, max_wait: float = 10.0):
    """Decorator: retry transient errors with exponential backoff + jitter."""
    return retry(
        retry=retry_if_exception(is_transient),
        stop=stop_after_attempt(attempts),
        wait=wait_exponential_jitter(exp_base=2, max=max_wait, jitter=0.5),
        reraise=True,
        before_sleep=lambda rs: log.warning(
            "retry.scheduled", attempt=rs.attempt_number, error=str(rs.outcome.exception())
        ),
    )


class RateLimiter:
    """Client-side politeness: at most one call per `min_interval` seconds.

    Shared by all callers of one dependency (e.g. every UJP download in a process),
    including retries, so a backfill never hammers a public service.
    """

    def __init__(self, min_interval: float, *, clock=time.monotonic) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._next = 0.0
        self._lock = asyncio.Lock()

    def set_min_interval(self, min_interval: float) -> None:
        """Change the pause at runtime; it applies from the next call on."""
        self.min_interval = min_interval

    async def wait(self) -> None:
        if self.min_interval <= 0:
            return
        async with self._lock:
            delay = self._next - self._clock()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next = self._clock() + self.min_interval


__all__ = [
    "AsyncRetrying",
    "CircuitBreaker",
    "CircuitOpenError",
    "RateLimiter",
    "State",
    "is_transient",
    "retry_transient",
]
