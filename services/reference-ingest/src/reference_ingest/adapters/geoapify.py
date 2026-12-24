"""Geoapify forward geocoding (requirement 9) with rate limit, retry and circuit breaker.

    GET https://api.geoapify.com/v1/geocode/search?housenumber=..&street=..&apiKey=..

The key can only be sent in the query string, so no URL may get into a log line or an error.
Only the address is sent, never the name of the recipient. Results come from OpenStreetMap and
other open data; pages that show them must credit Geoapify and OpenStreetMap.
"""

from __future__ import annotations

import re
import time

import httpx

from poraba_common.resilience import CircuitBreaker, RateLimiter, retry_transient
from reference_ingest.config import Settings
from reference_ingest.domain import (
    Location,
    Outcome,
    Place,
    Recipient,
    Source,
    Status,
    written_street,
)
from reference_ingest.metrics import GEOAPIFY_LATENCY
from reference_ingest.ports import GeocoderRejected

_HOUSE = re.compile(r"^0*(\d+)\s*([A-ZČŠŽ]?)$")


class GeoapifyGeocoder:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._key = settings.geoapify_api_key
        self.min_confidence = settings.geoapify_min_confidence
        self.client = httpx.AsyncClient(
            base_url=settings.geoapify_base_url,
            timeout=settings.geoapify_timeout_seconds,
            transport=transport,
        )
        self.limiter = RateLimiter(settings.geoapify_min_interval_seconds)
        self.breaker = CircuitBreaker(
            "geoapify",
            service=settings.service_name,
            failure_threshold=settings.geoapify_breaker_failure_threshold,
            reset_timeout=settings.geoapify_breaker_reset_seconds,
        )
        self._search = retry_transient(attempts=settings.geoapify_retry_attempts)(self._request)

    async def locate(self, recipient: Recipient, place: Place) -> Outcome:
        question = {
            "housenumber": f"{place.number}{place.suffix}",
            "street": written_street(recipient.address),
            "country": "Slovenia",
        }
        if place.postcode:
            question["postcode"] = place.postcode
        return choose(await self._search(question), place, self.min_confidence)

    async def _request(self, question: dict[str, str]) -> list[dict]:
        await self.limiter.wait()
        started = time.perf_counter()
        async with self.breaker:
            resp = await self.client.get(
                "/v1/geocode/search",
                params={
                    **question,
                    "filter": "countrycode:si",
                    "format": "json",
                    "limit": 5,
                    "apiKey": self._key,
                },
            )
            if resp.status_code >= 500 or resp.status_code == 429:
                # Not raise_for_status(): its message contains the URL with the key.
                raise httpx.HTTPStatusError(
                    f"Geoapify answered {resp.status_code}", request=resp.request, response=resp
                )
        if resp.status_code in (401, 403):
            raise GeocoderRejected(f"Geoapify answered {resp.status_code}: check the API key")
        if resp.status_code != 200:
            raise GeocoderRejected(f"Geoapify answered {resp.status_code}")
        GEOAPIFY_LATENCY.observe(time.perf_counter() - started)
        return resp.json()["results"]

    async def close(self) -> None:
        await self.client.aclose()


def choose(results: list[dict], place: Place, min_confidence: float) -> Outcome:
    """Accept a result only if it is sure, and the only one in Slovenia that fits."""
    houses, streets = [], []
    for r in results:
        if r.get("country_code") != "si" or r.get("rank", {}).get("confidence", 0) < min_confidence:
            continue
        if place.postcode and r.get("postcode") != place.postcode:
            continue
        house = _HOUSE.match(str(r.get("housenumber", "")).upper())
        if house and int(house[1]) == place.number:
            houses.append((r, house[2] != place.suffix))
        elif r.get("result_type") == "street":
            streets.append((r, True))
    fitting = houses or streets
    if not fitting or len({r.get("postcode") for r, _ in fitting}) != 1:
        return Outcome(Status.NOT_FOUND)
    best, is_approximate = min(fitting, key=lambda f: f[1])  # the exact number first
    location = Location(
        float(best["lat"]), float(best["lon"]), Source.GEOAPIFY, is_approximate=is_approximate
    )
    return Outcome(Status.LOCATED, location)
