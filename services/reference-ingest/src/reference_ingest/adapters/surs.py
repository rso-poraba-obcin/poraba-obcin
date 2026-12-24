"""Population of the municipalities from the PxWeb API of SURS, the statistical office.

    POST https://pxweb.stat.si/SiStatData/api/v1/sl/Data/05C4010S.px

One request returns every half-year since 2011, about 300 KB. No key is needed. SURS publishes
new numbers twice a year.
"""

from __future__ import annotations

from datetime import date

import httpx

from poraba_common.resilience import CircuitBreaker, retry_transient
from reference_ingest.config import Settings
from reference_ingest.domain import PopulationCount

_RESIDENTS, _AREA = "1", "2"  # codes in the variable MERITVE
_WHOLE_COUNTRY = "0"
_QUERY = {
    "query": [
        {"code": "MERITVE", "selection": {"filter": "item", "values": [_RESIDENTS, _AREA]}},
        {"code": "POLLETJE", "selection": {"filter": "all", "values": ["*"]}},
    ],
    "response": {"format": "json-stat2"},
}


class SursPopulation:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.url = settings.surs_population_url
        self.client = httpx.AsyncClient(
            timeout=settings.surs_timeout_seconds, transport=transport, follow_redirects=True
        )
        self.breaker = CircuitBreaker(
            "surs", service=settings.service_name, failure_threshold=5, reset_timeout=60
        )

    @retry_transient(attempts=3)
    async def fetch(self) -> list[PopulationCount]:
        async with self.breaker:
            resp = await self.client.post(self.url, json=_QUERY)
            resp.raise_for_status()
        return parse(resp.json())

    async def close(self) -> None:
        await self.client.aclose()


def parse(table: dict) -> list[PopulationCount]:
    """json-stat2: one flat list of values, the last dimension changes fastest."""
    positions = {d: table["dimension"][d]["category"]["index"] for d in table["id"]}
    step, steps = 1, {}
    for dimension, size in reversed(list(zip(table["id"], table["size"], strict=True))):
        steps[dimension] = step
        step *= size

    def value(**at: str) -> float | None:
        return table["value"][sum(positions[d][key] * steps[d] for d, key in at.items())]

    counts = []
    for sifra in positions["OBČINE"]:
        if sifra == _WHOLE_COUNTRY:
            continue
        for half in positions["POLLETJE"]:  # "2026H2" is 1 July 2026
            residents = value(OBČINE=sifra, POLLETJE=half, MERITVE=_RESIDENTS)
            area = value(OBČINE=sifra, POLLETJE=half, MERITVE=_AREA)
            if residents and area:  # Ankaran did not exist before 2015
                day = date(int(half[:4]), 1 if half.endswith("H1") else 7, 1)
                counts.append(PopulationCount(sifra, day, int(residents), float(area)))
    return counts
