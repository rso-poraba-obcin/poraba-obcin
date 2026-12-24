"""Composition root: build adapters, register health checks, wire the use cases."""

from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI

from poraba_common.api import create_app
from poraba_common.blob import BlobStore
from poraba_common.db import Database
from poraba_common.events import TransactionsMonthReplaced
from poraba_common.logs import get_logger
from poraba_common.messaging import EventBus
from poraba_common.reference import default as load_municipalities
from poraba_common.rpc import create_server, geocoding_pb2_grpc, population_pb2_grpc
from reference_ingest import __version__, api
from reference_ingest.adapters.analytics import AnalyticsRecipients
from reference_ingest.adapters.geoapify import GeoapifyGeocoder
from reference_ingest.adapters.population import SqlPopulation
from reference_ingest.adapters.repository import SqlRecipients, SqlRegister
from reference_ingest.adapters.rpc import GeocodingServicer, PopulationServicer
from reference_ingest.adapters.surs import SursPopulation
from reference_ingest.application import (
    CollectRecipients,
    HandleMonthReplaced,
    ImportRecipients,
    LoadRegister,
    LocateRecipients,
)
from reference_ingest.config import Settings
from reference_ingest.domain import Status
from reference_ingest.metrics import RECIPIENTS
from reference_ingest.population import RefreshPopulation

log = get_logger(__name__)
settings = Settings()

GAUGE_PAUSE_SECONDS = 30


class RegisterStore:
    """Creates the blob container on first use, so the service starts without blob storage."""

    def __init__(self, blob: BlobStore) -> None:
        self.blob = blob

    async def put(self, path: str, data: bytes) -> None:
        await self.blob.ensure_container()
        await self.blob.put(path, data, content_type="application/gzip")


async def _update_gauges(repo: SqlRecipients) -> None:
    while True:
        try:
            totals = dict.fromkeys(Status, 0)
            for status, _, _, n in await repo.counts():
                totals[status] += n
            for status, n in totals.items():
                RECIPIENTS.labels(status.value).set(n)
        except Exception as exc:
            log.warning("metrics.update_failed", error=f"{type(exc).__name__}: {exc}")
        await asyncio.sleep(GAUGE_PAUSE_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database(settings.database_url, settings.database_pool_size)
    blob = BlobStore(settings.blob_connection_string, settings.blob_container)
    bus = EventBus(settings.nats_url, settings.service_name, settings.nats_connect_timeout_seconds)
    config = app.state.config

    # Locations are read from the database alone. Without NATS, blob storage or Geoapify only
    # new recipients wait. Blob storage is needed just to load a register, so it is not checked.
    health.register("database", db.check)
    health.register("nats", bus.check, critical=False)

    recipients, register = SqlRecipients(db), SqlRegister(db)
    geoapify = GeoapifyGeocoder(settings) if settings.geoapify_api_key else None
    if geoapify is None:
        log.warning("geoapify.no_key", effect="addresses missing in the register wait")
    worker = LocateRecipients(
        recipients,
        register,
        geoapify,
        daily_limit=settings.geoapify_daily_limit,
        enabled=settings.geoapify_enabled,
    )
    config.on_change("geoapify_enabled", worker.set_enabled)
    config.on_change("geoapify_daily_limit", worker.set_daily_limit)
    collect = CollectRecipients(recipients, worker)
    analytics = AnalyticsRecipients(settings.analytics_api_url, service=settings.service_name)
    import_recipients = ImportRecipients(analytics, collect, load_municipalities().codes())
    population, surs = SqlPopulation(db), SursPopulation(settings)
    refresh_population = RefreshPopulation(
        surs,
        population,
        load_municipalities().codes(),
        max_age=timedelta(hours=settings.surs_refresh_hours),
    )

    app.state.recipients = recipients
    app.state.register = register
    app.state.load_register = LoadRegister(RegisterStore(blob), register, recipients, worker)
    app.state.import_recipients = import_recipients
    app.state.population = population
    app.state.refresh_population = refresh_population

    async def on_connected() -> None:
        await config.start(bus.js)
        bus.subscribe(
            TransactionsMonthReplaced,
            HandleMonthReplaced(collect),
            durable=settings.consumer_durable_name,
        )

    grpc_server = await create_server(settings.service_name, f"[::]:{settings.grpc_port}")
    geocoding_pb2_grpc.add_GeocodingServicer_to_server(GeocodingServicer(recipients), grpc_server)
    population_pb2_grpc.add_PopulationServicer_to_server(
        PopulationServicer(population), grpc_server
    )
    await grpc_server.start()
    worker.start()
    refresh_population.start()
    gauges = asyncio.create_task(_update_gauges(recipients), name="recipient-gauges")
    bus.start(on_connected)
    try:
        yield
    finally:
        await grpc_server.stop(grace=5)
        gauges.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await gauges
        await import_recipients.close()
        await refresh_population.close()
        await surs.close()
        await worker.close()
        await config.close()
        await bus.close()
        await analytics.close()
        if geoapify:
            await geoapify.close()
        await blob.close()
        await db.close()


app, health = create_app(
    settings,
    title="reference-ingest",
    description=(
        "Locates the organisations that municipalities pay. Addresses are looked up in the GURS "
        "address register, the rest at Geoapify. Individuals are neither stored nor located. "
        "Also keeps the population of the municipalities, from SURS. Other services read both "
        "over gRPC (`poraba.reference.v1.Geocoding` and `poraba.reference.v1.Population`)."
    ),
    version=__version__,
    lifespan=lifespan,
    openapi_tags=[
        {"name": "recipients", "description": "Collected recipients and their locations"},
        {"name": "register", "description": "GURS address register"},
        {"name": "population", "description": "Population of the municipalities, from SURS"},
        {"name": "imports", "description": "Recipients of older months, from analytics-api"},
    ],
)
app.include_router(api.recipients_router)
app.include_router(api.register_router)
app.include_router(api.population_router)
app.include_router(api.imports_router)
