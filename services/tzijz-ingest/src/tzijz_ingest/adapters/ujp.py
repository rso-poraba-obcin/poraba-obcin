"""UJP TZIJZ download adapter with rate limit, retry and circuit breaker (requirement 13).

Real source: the TZIJZ search app (https://storitve.ujp.gov.si/dostop/tzijz/) has an
"Izvoz v Excel" button that is a plain GET:

    https://storitve.ujp.gov.si/RPU/zdijz/Excel.aspx?DatumOd=01.01.2016&DatumDo=31.01.2016&Davcna=67593321

It returns an XLSX (sheet "Podatki"): rows 1-3 are the date range and the payer, row 5
the column headers (# DATUM ZNESEK VALUTA RAČUN PREJEMNIK SEDEŽ NAMEN), then one row per
payment. One query may span at most one month; above 100 000 hits UJP returns CSV
instead (the largest municipality, Ljubljana, has ~4 000 per month). UJP keeps the
last ten years. A month without payments is a valid XLSX with no data rows.

Locally the `mock-ujp` container serves fixture files under `{base}/{obcina}/{period}.xlsx`.
"""

from __future__ import annotations

import time

import httpx

from poraba_common import context
from poraba_common.resilience import CircuitBreaker, RateLimiter, retry_transient
from tzijz_ingest.config import Settings
from tzijz_ingest.domain import MonthKey, RawFile
from tzijz_ingest.metrics import DOWNLOADED_BYTES, UJP_LATENCY
from tzijz_ingest.municipalities import Municipalities
from tzijz_ingest.ports import SourceNotFound

_ZIP_MAGIC = b"PK\x03\x04"


class UnexpectedResponse(Exception):
    """UJP answered 200 but not with an XLSX (error page, CSV for >100k rows, ...)."""


class UjpSource:
    def __init__(self, settings: Settings, municipalities: Municipalities) -> None:
        self.base = settings.ujp_base_url.rstrip("/")
        self.template = settings.ujp_url_template
        self.municipalities = municipalities
        self.client = httpx.AsyncClient(timeout=settings.ujp_timeout_seconds, follow_redirects=True)
        self.limiter = RateLimiter(settings.ujp_min_interval_seconds)
        self.breaker = CircuitBreaker(
            "ujp",
            service=settings.service_name,
            failure_threshold=settings.ujp_breaker_failure_threshold,
            reset_timeout=settings.ujp_breaker_reset_seconds,
        )
        self.download = retry_transient(attempts=settings.ujp_retry_attempts)(self._download)

    def url_for(self, key: MonthKey) -> str:
        m = self.municipalities.get(key.obcina)
        return self.template.format(
            base=self.base,
            obcina=key.obcina,
            period=key.period,
            davcna=m.davcna if m else "",
            date_from=key.first_day.strftime("%d.%m.%Y"),
            date_to=key.last_day.strftime("%d.%m.%Y"),
        )

    async def _download(self, key: MonthKey) -> RawFile:
        url = self.url_for(key)
        await self.limiter.wait()
        started = time.perf_counter()
        async with self.breaker:
            resp = await self.client.get(url, headers=context.outgoing_headers())
            if resp.status_code != 404:
                resp.raise_for_status()
        if resp.status_code == 404:  # "no data yet" is not a dependency failure
            raise SourceNotFound(url)
        UJP_LATENCY.observe(time.perf_counter() - started)
        DOWNLOADED_BYTES.inc(len(resp.content))
        if not resp.content.startswith(_ZIP_MAGIC):
            ctype = resp.headers.get("content-type", "?")
            raise UnexpectedResponse(f"expected XLSX from {url}, got {ctype}")
        return RawFile(data=resp.content, source_url=url)

    async def close(self) -> None:
        await self.client.aclose()
