"""Composition root."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from analytics_api import __version__, api
from analytics_api.adapters.repository import SqlAnalytics
from analytics_api.application import ApplyMonthReplaced
from analytics_api.config import Settings
from poraba_common.api import create_app
from poraba_common.db import Database
from poraba_common.events import TransactionsMonthReplaced
from poraba_common.messaging import EventBus
from poraba_common.reference import default as load_municipalities

settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database(settings.database_url, settings.database_pool_size)
    bus = EventBus(settings.nats_url, settings.service_name, settings.nats_connect_timeout_seconds)
    await bus.connect()
    health.register("database", db.check)
    health.register("nats", bus.check)

    analytics = SqlAnalytics(db)
    app.state.analytics = analytics
    app.state.municipalities = load_municipalities()

    handler = ApplyMonthReplaced(analytics)

    async def on_month_replaced(envelope) -> None:
        await handler(envelope)

    bus.subscribe(
        TransactionsMonthReplaced, on_month_replaced, durable=settings.consumer_durable_name
    )
    try:
        yield
    finally:
        await bus.close()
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
    openapi_tags=[{"name": "spending", "description": "Aggregates for the map and profiles"}],
)
app.include_router(api.router)
