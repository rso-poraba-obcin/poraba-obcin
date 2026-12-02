import httpx
import pytest

from poraba_common.resilience import CircuitBreaker, CircuitOpenError, State, retry_transient


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


async def _fail(breaker: CircuitBreaker) -> None:
    with pytest.raises(ConnectionError):
        async with breaker:
            raise ConnectionError("down")


async def test_breaker_opens_then_half_opens_then_closes():
    clock = Clock()
    b = CircuitBreaker("dep", service="test", failure_threshold=2, reset_timeout=10, clock=clock)
    await _fail(b)
    assert b.state is State.CLOSED
    await _fail(b)
    assert b.state is State.OPEN
    with pytest.raises(CircuitOpenError):
        async with b:
            pass
    clock.t = 10
    assert b.state is State.HALF_OPEN
    async with b:
        pass
    assert b.state is State.CLOSED


async def test_half_open_failure_reopens_immediately():
    clock = Clock()
    b = CircuitBreaker("dep2", service="test", failure_threshold=1, reset_timeout=5, clock=clock)
    await _fail(b)
    clock.t = 5
    await _fail(b)
    assert b.state is State.OPEN


async def test_client_errors_do_not_trip_breaker():
    b = CircuitBreaker("dep3", service="test", failure_threshold=1)
    resp = httpx.Response(404, request=httpx.Request("GET", "http://x"))
    with pytest.raises(httpx.HTTPStatusError):
        async with b:
            resp.raise_for_status()
    assert b.state is State.CLOSED


async def test_retry_only_transient_errors():
    calls = {"n": 0}

    @retry_transient(attempts=3, max_wait=0.01)
    async def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ConnectError("boom")
        return "ok"

    assert await flaky() == "ok"
    assert calls["n"] == 3

    @retry_transient(attempts=3, max_wait=0.01)
    async def bad_request():
        calls["n"] += 1
        raise ValueError("not transient")

    calls["n"] = 0
    with pytest.raises(ValueError):
        await bad_request()
    assert calls["n"] == 1
