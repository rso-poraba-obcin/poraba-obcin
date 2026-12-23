"""Composition root: build adapters, register health checks, wire the use case."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from poraba_common.api import create_app
from poraba_common.blob import BlobStore
from poraba_common.db import Database
from poraba_common.messaging import EventBus
from poraba_common.reference import default as load_municipalities
from tzijz_ingest import __version__, api
from tzijz_ingest.adapters.messaging import NatsEventPublisher
from tzijz_ingest.adapters.repository import SqlFetchRepository
from tzijz_ingest.adapters.ujp import UjpSource
from tzijz_ingest.application import Backfill, FetchMonth
from tzijz_ingest.config import Settings

settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database(settings.database_url, settings.database_pool_size)
    blob = BlobStore(settings.blob_connection_string, settings.blob_container)
    bus = EventBus(settings.nats_url, settings.service_name, settings.nats_connect_timeout_seconds)
    municipalities = load_municipalities()
    ujp = UjpSource(settings, municipalities)

    config = app.state.config
    downloads_enabled = asyncio.Event()

    def switch_downloads(is_on: bool) -> None:
        if is_on:
            downloads_enabled.set()
        else:
            downloads_enabled.clear()

    switch_downloads(settings.ujp_downloads_enabled)
    config.on_change("ujp_downloads_enabled", switch_downloads)
    config.on_change("ujp_min_interval_seconds", ujp.limiter.set_min_interval)
    await bus.connect()
    await config.start(bus.js)
    await blob.ensure_container()

    health.register("database", db.check)
    health.register("nats", bus.check)
    health.register("blob", blob.check)

    repo = SqlFetchRepository(db)
    app.state.fetch_repo = repo
    fetch_month = FetchMonth(
        ujp,
        blob,
        repo,
        NatsEventPublisher(bus),
        enabled=downloads_enabled,
    )
    backfill = Backfill(fetch_month, repo, breaker_wait_seconds=settings.ujp_breaker_reset_seconds)
    app.state.municipalities = municipalities
    app.state.fetch_month = fetch_month
    app.state.backfill = backfill
    try:
        yield
    finally:
        await backfill.close()
        await config.close()
        await bus.close()
        await ujp.close()
        await blob.close()
        await db.close()


app, health = create_app(
    settings,
    title="tzijz-ingest",
    description="Fetches municipal payments from UJP TZIJZ and archives the raw XLSX files.",
    version=__version__,
    lifespan=lifespan,
    openapi_tags=[
        {"name": "fetches", "description": "UJP download log and manual triggers"},
        {"name": "backfills", "description": "Historical ingest of many municipality-months"},
        {"name": "municipalities", "description": "SURS code to UJP tax number mapping"},
    ],
)
app.include_router(api.router)
app.include_router(api.backfills)
app.include_router(api.municipalities_router)
