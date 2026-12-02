"""Composition root."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from poraba_common.api import create_app
from poraba_common.blob import BlobStore
from poraba_common.db import Database
from poraba_common.events import MonthFetched
from poraba_common.messaging import EventBus
from processing import __version__, api
from processing.adapters.eventstore import SqlEventStore
from processing.application import HandleMonthFetched
from processing.config import Settings

settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database(settings.database_url, settings.database_pool_size)
    blob = BlobStore(settings.blob_connection_string, settings.blob_container)
    bus = EventBus(settings.nats_url, settings.service_name, settings.nats_connect_timeout_seconds)
    store = SqlEventStore(db)

    await bus.connect()
    health.register("database", db.check)
    health.register("nats", bus.check)
    health.register("blob", blob.check)

    app.state.event_store = store
    handler = HandleMonthFetched(blob, store, settings.service_name)

    async def on_month_fetched(envelope):
        await handler(envelope)

    bus.subscribe(MonthFetched, on_month_fetched, durable=settings.consumer_durable_name)
    try:
        yield
    finally:
        await bus.close()
        await blob.close()
        await db.close()


app, health = create_app(
    settings,
    title="processing",
    description=(
        "Parses raw payment files, keeps the event store (write model) and the read models. "
        "Read models can be rebuilt at any time by replaying the event store."
    ),
    version=__version__,
    lifespan=lifespan,
    openapi_tags=[
        {"name": "read model", "description": "Query side (CQRS)"},
        {"name": "admin", "description": "Operational endpoints (JWT-protected via gateway later)"},
    ],
)
app.include_router(api.queries)
app.include_router(api.admin)
