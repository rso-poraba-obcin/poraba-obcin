"""Composition root."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from analytics_api import __version__, api
from analytics_api.adapters.locations import GrpcLocations
from analytics_api.adapters.repository import SqlAnalytics
from analytics_api.application import ApplyMonthReplaced
from analytics_api.cache import ResponseCache
from analytics_api.config import Settings
from poraba_common.api import create_app
from poraba_common.db import Database
from poraba_common.events import TransactionsMonthReplaced
from poraba_common.messaging import EventBus
from poraba_common.reference import default as load_municipalities

settings = Settings()

# Sent after new data was applied: every replica clears its response cache.
DATA_CHANGED = "analytics.data_changed"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database(settings.database_url, settings.database_pool_size)
    bus = EventBus(settings.nats_url, settings.service_name, settings.nats_connect_timeout_seconds)
    # The map and profiles are read from the database alone, so they also work without NATS;
    # only new data waits.
    health.register("database", db.check)
    health.register("nats", bus.check, critical=False)

    analytics = SqlAnalytics(db)
    app.state.analytics = analytics
    app.state.municipalities = load_municipalities()
    # Only the map of recipients needs it; everything else works without reference-ingest.
    locations = GrpcLocations(
        settings.reference_grpc_address,
        service=settings.service_name,
        timeout=settings.reference_timeout_seconds,
    )
    app.state.locations = locations
    cache = ResponseCache(settings.response_cache_seconds, service=settings.service_name)
    app.state.response_cache = cache
    app.state.config.on_change("response_cache_seconds", cache.set_max_age)

    handler = ApplyMonthReplaced(analytics)

    async def on_month_replaced(envelope) -> None:
        if await handler(envelope):
            cache.clear()
            await bus.broadcast(DATA_CHANGED)

    async def on_connected() -> None:
        await app.state.config.start(bus.js)
        await bus.listen(DATA_CHANGED, lambda _data: cache.clear())
        bus.subscribe(
            TransactionsMonthReplaced, on_month_replaced, durable=settings.consumer_durable_name
        )

    bus.start(on_connected)
    try:
        yield
    finally:
        await app.state.config.close()
        await bus.close()
        await locations.close()
        await db.close()


app, health = create_app(
    settings,
    title="analytics-api",
    description=(
        "Read side for the UI: municipal spending per year, month and recipient, built from "
        "`transactions.month.replaced` events. `spending` is the net figure without salaries, "
        "taxes and transfers to the municipality's own accounts."
    ),
    version=__version__,
    lifespan=lifespan,
    openapi_tags=[
        {"name": "spending", "description": "Aggregates for the map and profiles"},
        {"name": "internal", "description": "For other services, not public"},
    ],
)
app.include_router(api.router)
app.include_router(api.internal)
