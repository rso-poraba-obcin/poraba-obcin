"""NATS JetStream publishing and durable consumers (requirement 18).

- Streams are declared in code (`STREAMS`) and created/updated idempotently on startup.
- Publishing sets `Nats-Msg-Id = event_id`, so JetStream drops duplicates within its window.
- Consumers are durable pull consumers with explicit ack. A handler that raises gets the
  message redelivered (with backoff) up to `max_deliver` times. If a service is down, its
  messages wait in the stream until it comes back (requirement 13).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta

import nats
from nats.aio.client import Client as NATS
from nats.js import JetStreamContext
from nats.js.api import AckPolicy, ConsumerConfig, RetentionPolicy, StorageType, StreamConfig
from nats.js.errors import NotFoundError

from poraba_common import context
from poraba_common.events.envelope import Envelope, EventPayload
from poraba_common.logs import get_logger
from poraba_common.metrics import EVENT_LATENCY, EVENTS_CONSUMED, EVENTS_PUBLISHED

log = get_logger(__name__)

# One stream per producing service. Subjects equal event types.
STREAMS: dict[str, list[str]] = {
    "TZIJZ": ["tzijz.>"],
    "REFERENCE": ["reference.>"],
    "TRANSACTIONS": ["transactions.>"],
}

Handler = Callable[[Envelope], Awaitable[None]]


class EventBus:
    def __init__(self, url: str, service: str, connect_timeout: float = 5.0) -> None:
        self.url = url
        self.service = service
        self.connect_timeout = connect_timeout
        self.nc: NATS | None = None
        self.js: JetStreamContext | None = None
        self._tasks: list[asyncio.Task] = []
        self._stopping = asyncio.Event()

    async def connect(self) -> None:
        self.nc = await nats.connect(
            self.url,
            name=self.service,
            connect_timeout=self.connect_timeout,
            max_reconnect_attempts=-1,
            reconnect_time_wait=2,
        )
        self.js = self.nc.jetstream()
        await self._ensure_streams()
        log.info("nats.connected", url=self.url)

    async def _ensure_streams(self) -> None:
        assert self.js
        for name, subjects in STREAMS.items():
            cfg = StreamConfig(
                name=name,
                subjects=subjects,
                retention=RetentionPolicy.LIMITS,
                storage=StorageType.FILE,
                duplicate_window=timedelta(hours=2).total_seconds(),
                max_age=timedelta(days=30).total_seconds(),
            )
            try:
                await self.js.stream_info(name)
                await self.js.update_stream(cfg)
            except NotFoundError:
                await self.js.add_stream(cfg)

    async def publish(self, envelope: Envelope) -> None:
        assert self.js, "EventBus.connect() was not called"
        await self.js.publish(
            envelope.subject,
            envelope.model_dump_json().encode(),
            headers={"Nats-Msg-Id": str(envelope.event_id)},
        )
        EVENTS_PUBLISHED.labels(self.service, envelope.event_type).inc()
        log.info(
            "event.published",
            event_type=envelope.event_type,
            event_id=str(envelope.event_id),
            stream_id=envelope.stream_id,
        )

    def subscribe(
        self,
        payload_cls: type[EventPayload],
        handler: Handler,
        *,
        durable: str,
        max_deliver: int = 10,
        batch: int = 10,
    ) -> None:
        """Start a background task consuming `payload_cls.event_type` with a durable consumer."""
        task = asyncio.create_task(
            self._consume(payload_cls, handler, durable, max_deliver, batch),
            name=f"consumer:{durable}",
        )
        self._tasks.append(task)

    async def _consume(
        self,
        payload_cls: type[EventPayload],
        handler: Handler,
        durable: str,
        max_deliver: int,
        batch: int,
    ) -> None:
        assert self.js
        subject = payload_cls.event_type
        sub = await self.js.pull_subscribe(
            subject,
            durable=durable,
            config=ConsumerConfig(
                ack_policy=AckPolicy.EXPLICIT,
                max_deliver=max_deliver,
                ack_wait=60,
            ),
        )
        model = Envelope[payload_cls]
        log.info("consumer.started", subject=subject, durable=durable)
        while not self._stopping.is_set():
            try:
                msgs = await sub.fetch(batch, timeout=5)
            except TimeoutError:
                continue
            except Exception:
                log.warning("consumer.fetch_failed", subject=subject, exc_info=True)
                await asyncio.sleep(2)
                continue
            for msg in msgs:
                await self._handle(msg, model, handler, subject)

    async def _handle(self, msg, model: type[Envelope], handler: Handler, subject: str) -> None:
        try:
            envelope = model.model_validate_json(msg.data)
        except Exception:
            log.error("event.invalid", subject=subject, exc_info=True)
            EVENTS_CONSUMED.labels(self.service, subject, "invalid").inc()
            await msg.term()
            return
        with context.bound(envelope.correlation_id, envelope.tenant_id):
            start = time.perf_counter()
            try:
                await handler(envelope)
            except Exception:
                delivered = msg.metadata.num_delivered
                log.exception(
                    "event.handler_failed", event_id=str(envelope.event_id), attempt=delivered
                )
                EVENTS_CONSUMED.labels(self.service, subject, "failed").inc()
                await msg.nak(delay=min(2**delivered, 60))
                return
            finally:
                EVENT_LATENCY.labels(self.service, subject).observe(time.perf_counter() - start)
            await msg.ack()
            EVENTS_CONSUMED.labels(self.service, subject, "ok").inc()
            log.info("event.handled", event_id=str(envelope.event_id), stream_id=envelope.stream_id)

    async def check(self) -> None:
        """Readiness check."""
        if not (self.nc and self.nc.is_connected):
            raise RuntimeError("not connected to NATS")

    async def close(self) -> None:
        self._stopping.set()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        if self.nc:
            await self.nc.drain()
