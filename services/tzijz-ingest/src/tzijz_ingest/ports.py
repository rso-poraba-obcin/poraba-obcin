from __future__ import annotations

from typing import Protocol

from poraba_common.events import MonthFetched
from tzijz_ingest.domain import Fetch, MonthKey, RawFile


class SourceNotFound(Exception):
    """The source has no file for this month."""


class PaymentSource(Protocol):
    def url_for(self, key: MonthKey) -> str: ...
    async def download(self, key: MonthKey) -> RawFile: ...


class RawStore(Protocol):
    async def put(self, path: str, data: bytes) -> None: ...


class FetchRepository(Protocol):
    async def add(self, fetch: Fetch) -> Fetch: ...
    async def update(self, fetch: Fetch) -> None: ...
    async def last_published(self, key: MonthKey) -> Fetch | None: ...
    async def get(self, fetch_id: int) -> Fetch | None: ...
    async def list(self, obcina: str | None, period: str | None, limit: int) -> list[Fetch]: ...


class EventPublisher(Protocol):
    async def month_fetched(self, key: MonthKey, payload: MonthFetched) -> None: ...
