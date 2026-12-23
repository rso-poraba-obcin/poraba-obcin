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
from processing.adapters.payments import SqlPayments, replace_block
from processing.application import HandleMonthFetched, ProcessMonth, Reprocess
from processing.config import Settings

settings = Settings()


def _replace_payments(obcina, period, items):
    async def step(session) -> None:
        await replace_block(session, obcina, period, items)

    return step


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database(settings.database_url, settings.database_pool_size)
    blob = BlobStore(settings.blob_connection_string, settings.blob_container)
    bus = EventBus(settings.nats_url, settings.service_name, settings.nats_connect_timeout_seconds)
    store = SqlEventStore(db)

    # Payments are read from the database alone. Without NATS or blob storage only the
    # processing of new files waits.
    health.register("database", db.check)
    health.register("nats", bus.check, critical=False)
    health.register("blob", blob.check, critical=False)

    process = ProcessMonth(blob, store, bus, _replace_payments, settings.service_name)
    handler = HandleMonthFetched(process, store, bus)
    reprocess = Reprocess(process, store, concurrency=settings.reprocess_concurrency)
    app.state.event_store = store
    app.state.payments = SqlPayments(db)
    app.state.reprocess = reprocess

    async def on_connected() -> None:
        await app.state.config.start(bus.js)
        bus.subscribe(MonthFetched, handler, durable=settings.consumer_durable_name)

    bus.start(on_connected)
    try:
        yield
    finally:
        await reprocess.close()
        await app.state.config.close()
        await bus.close()
        await blob.close()
        await db.close()


app, health = create_app(
    settings,
    title="processing",
    description=(
        "Parses raw payment files into categorised payments, keeps the event store (write "
        "model) and the read models, and publishes `transactions.month.replaced`. Read models "
        "can be rebuilt at any time by replaying events or reprocessing the archived files."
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
