"""Reads recipients of older months from analytics-api."""

from __future__ import annotations

import httpx

from poraba_common import context
from poraba_common.resilience import CircuitBreaker, retry_transient
from reference_ingest.domain import Recipient


class AnalyticsRecipients:
    def __init__(self, base_url: str, *, service: str) -> None:
        self.client = httpx.AsyncClient(base_url=base_url, timeout=30)
        self.breaker = CircuitBreaker("analytics-api", service=service)

    @retry_transient(attempts=4)
    async def recipients(self, sifra: str) -> list[Recipient]:
        async with self.breaker:
            resp = await self.client.get(
                f"/internal/v1/municipalities/{sifra}/recipients",
                headers=context.outgoing_headers(),
            )
            resp.raise_for_status()
        return [Recipient(r["name"], r["address"]) for r in resp.json()]

    async def close(self) -> None:
        await self.client.aclose()
