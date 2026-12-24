from __future__ import annotations

from collections.abc import AsyncIterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from reference_ingest.domain import (
    Outcome,
    Place,
    PopulationCount,
    PopulationState,
    Recipient,
    RegisterLoad,
    RegisterPoint,
)


class GeocoderRejected(Exception):
    """The geocoder refuses our requests, e.g. because the API key is wrong."""


@dataclass(frozen=True)
class Unmatched:
    recipient: Recipient
    known_postcodes: frozenset[str]  # of the same recipient and place in older payments
    was_asked: bool  # the geocoder already had no result


class RecipientRepository(Protocol):
    async def add(self, recipients: Sequence[Recipient]) -> int: ...
    async def next_unmatched(self, limit: int) -> list[Unmatched]: ...
    async def save(self, outcomes: Sequence[tuple[Recipient, Outcome]]) -> None: ...
    async def match_all_again(self) -> None: ...
    async def next_waiting(self) -> tuple[Recipient, Place] | None: ...
    async def save_answer(self, place: Place, outcome: Outcome) -> int: ...
    async def count_request(self, day: date) -> None: ...
    async def requests_on(self, day: date) -> int: ...
    async def locate(self, recipients: Sequence[Recipient]) -> dict[Recipient, Outcome]: ...


class AddressRegister(Protocol):
    async def replace(self, points: AsyncIterable[tuple], load: RegisterLoad) -> int: ...
    async def latest(self) -> RegisterLoad | None: ...
    async def find(self, places: Sequence[tuple[str, int]]) -> list[RegisterPoint]: ...


class FileStore(Protocol):
    async def put(self, path: str, data: bytes) -> None: ...


class Geocoder(Protocol):
    async def locate(self, recipient: Recipient, place: Place) -> Outcome: ...


class RecipientSource(Protocol):
    async def recipients(self, sifra: str) -> list[Recipient]: ...


class PopulationSource(Protocol):
    async def fetch(self) -> list[PopulationCount]: ...


class PopulationRepository(Protocol):
    async def replace(self, counts: Sequence[PopulationCount], loaded_at: datetime) -> None: ...
    async def state(self) -> PopulationState | None: ...
    async def yearly(self, since: int) -> dict[date, list[PopulationCount]]: ...
