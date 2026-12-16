"""Request/event context propagated through logs, events and outgoing calls.

- correlation_id: one id for a whole flow (HTTP request -> events -> downstream work).
- tenant_id: the tenant on whose behalf work is done (requirement 10). None = shared/public data.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import structlog

CORRELATION_HEADER = "X-Correlation-ID"
TENANT_HEADER = "X-Tenant-ID"

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_tenant_id: ContextVar[str | None] = ContextVar("tenant_id", default=None)


def new_id() -> str:
    return uuid.uuid4().hex


def correlation_id() -> str:
    cid = _correlation_id.get()
    if cid is None:
        cid = new_id()
        _correlation_id.set(cid)
        structlog.contextvars.bind_contextvars(correlation_id=cid)
    return cid


def tenant_id() -> str | None:
    return _tenant_id.get()


@contextmanager
def bound(correlation: str | None = None, tenant: str | None = None) -> Iterator[None]:
    """Bind context for the duration of a request or event handler."""
    cid = correlation or new_id()
    t1 = _correlation_id.set(cid)
    t2 = _tenant_id.set(tenant)
    tokens = structlog.contextvars.bind_contextvars(correlation_id=cid, tenant_id=tenant)
    try:
        yield
    finally:
        structlog.contextvars.reset_contextvars(**tokens)
        _correlation_id.reset(t1)
        _tenant_id.reset(t2)


def outgoing_headers() -> dict[str, str]:
    headers = {CORRELATION_HEADER: correlation_id()}
    if (t := tenant_id()) is not None:
        headers[TENANT_HEADER] = t
    return headers
