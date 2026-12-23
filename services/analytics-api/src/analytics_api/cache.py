"""In-memory cache of finished JSON responses (requirement 20: the bottleneck of the load test).

The read model only changes when `transactions.month.replaced` arrives, but every request used
to run its SQL and build its JSON again. Now the answer is kept until the data changes:

- the replica that applies an event clears its cache and tells the others over NATS,
- `max_age_seconds` limits how old an answer can get if that message is lost.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from urllib.parse import urlencode

from fastapi import Request, Response
from fastapi.routing import APIRoute
from prometheus_client import Counter

LOOKUPS = Counter("response_cache_lookups_total", "Response cache lookups", ["service", "result"])


class ResponseCache:
    def __init__(
        self,
        max_age_seconds: float,
        *,
        max_entries: int = 5000,
        service: str = "analytics-api",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_age_seconds = max_age_seconds
        self.max_entries = max_entries
        self.service = service
        self._clock = clock
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()  # oldest use first
        self._pending: dict[str, asyncio.Lock] = {}
        self._generation = 0

    def clear(self) -> None:
        self._entries.clear()
        self._generation += 1  # answers still being built come from the old data

    def set_max_age(self, seconds: float) -> None:
        self.max_age_seconds = seconds
        self.clear()

    def _find(self, key: str) -> bytes | None:
        entry = self._entries.get(key)
        if entry is None or self._clock() - entry[0] >= self.max_age_seconds:
            return None
        self._entries.move_to_end(key)
        return entry[1]

    async def get(self, key: str, build: Callable[[], Awaitable[Response]]) -> Response:
        """The stored answer, or the one from `build`. Requests for one key build it once."""
        if self.max_age_seconds <= 0:
            return await build()
        if (body := self._find(key)) is not None:
            return self._hit(body)
        lock = self._pending.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                if (body := self._find(key)) is not None:  # built while this one waited
                    return self._hit(body)
                LOOKUPS.labels(self.service, "miss").inc()
                generation, started = self._generation, self._clock()
                response = await build()
                if response.status_code == 200 and generation == self._generation:
                    self._entries[key] = (started, bytes(response.body))
                    self._entries.move_to_end(key)
                    while len(self._entries) > self.max_entries:
                        self._entries.popitem(last=False)
                return response
        finally:
            if not lock.locked() and self._pending.get(key) is lock:
                del self._pending[key]

    def _hit(self, body: bytes) -> Response:
        LOOKUPS.labels(self.service, "hit").inc()
        return Response(body, media_type="application/json")


class CachedRoute(APIRoute):
    """Route class: GET responses come from `app.state.response_cache`."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def cached(request: Request) -> Response:
            key = f"{request.url.path}?{urlencode(sorted(request.query_params.multi_items()))}"
            cache: ResponseCache = request.app.state.response_cache
            return await cache.get(key, lambda: handler(request))

        return cached
