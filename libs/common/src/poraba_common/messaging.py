"""NATS JetStream publishing and durable consumers (requirement 18).

- Streams are declared in code (`STREAMS`) and created/updated idempotently on startup.
- Publishing sets `Nats-Msg-Id = event_id`, so JetStream drops duplicates within its window.
- Consumers are durable pull consumers with explicit ack. If a service is down, its messages
  wait in the stream until it comes back (requirement 13).
- A handler that raises gets the message again, with a growing pause (at most a minute), until
  it succeeds: an outage of any length loses nothing. Only `PermanentError` ends the retries.
- `broadcast`/`listen` are plain NATS messages: every running replica gets them, nothing is
  stored. Use them for hints such as "clear your cache", never for data.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import nats
import nats.errors
from nats.aio.client import Client as NATS
from nats.aio.msg import Msg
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

MAX_RETRY_PAUSE_SECONDS = 60

Handler = Callable[[Envelope], Awaitable[None]]


class PermanentError(Exception):
    """Raise from an event handler if trying again cannot help, e.g. the file is broken."""


def retry_pause(delivered: int) -> int:
    """Seconds before the next delivery: 2, 4, 8 ... up to a minute."""
    return min(2 ** min(delivered, 10), MAX_RETRY_PAUSE_SECONDS)


class EventBus:
    def __init__(self, url: str, service: str, connect_timeout: float = 5.0) -> None:
        self.url = url
        self.service = service
        self.connect_timeout = connect_timeout
        self.nc: NATS | None = None
        self.js: JetStreamContext | None = None
        self._tasks: list[asyncio.Task] = []
        self._starting: asyncio.Task | None = None
        self._stopping = asyncio.Event()

    async def connect(self) -> None:
        """Connect and declare the streams. Waits for as long as NATS is not available."""
        self.nc = await nats.connect(
            self.url,
            name=self.service,
            connect_timeout=self.connect_timeout,
            max_reconnect_attempts=-1,
            reconnect_time_wait=2,
            error_cb=self._on_error,
            disconnected_cb=self._on_disconnected,
            reconnected_cb=self._on_reconnected,
        )
        js = self.nc.jetstream()
        while True:
            try:
                await self._ensure_streams(js)
                break
            except nats.errors.Error as exc:  # connected, but JetStream is still starting
                log.warning("nats.not_ready", error=_text(exc))
                await asyncio.sleep(2)
        self.js = js
        log.info("nats.connected", url=self.url)

    def start(self, on_connected: Callable[[], Awaitable[None]]) -> None:
        """Connect in the background, then run `on_connected` (e.g. subscribe).

        For services that can answer requests without NATS: they start and keep running
        while it is down.
        """

        async def run() -> None:
            await self.connect()
            await on_connected()

        self._starting = asyncio.create_task(run(), name="nats-start")
        self._starting.add_done_callback(_report_failure)

    async def _on_error(self, exc: Exception) -> None:
        log.warning("nats.error", error=_text(exc))

    async def _on_disconnected(self) -> None:
        if not self._stopping.is_set():
            log.warning("nats.disconnected")

    async def _on_reconnected(self) -> None:
        log.info("nats.reconnected")

    async def _ensure_streams(self, js: JetStreamContext) -> None:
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
                await js.stream_info(name)
                await js.update_stream(cfg)
            except NotFoundError:
                await js.add_stream(cfg)

    async def publish(self, envelope: Envelope) -> None:
        if self.js is None:
            raise ConnectionError("not connected to NATS")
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
        batch: int = 10,
    ) -> None:
        """Start a background task consuming `payload_cls.event_type` with a durable consumer."""
        task = asyncio.create_task(
            self._consume(payload_cls, handler, durable, batch),
            name=f"consumer:{durable}",
        )
        self._tasks.append(task)

    async def _consume(
        self,
        payload_cls: type[EventPayload],
        handler: Handler,
        durable: str,
        batch: int,
    ) -> None:
        subject = payload_cls.event_type
        sub = await self._pull_subscription(subject, durable)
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

    async def _pull_subscription(
        self, subject: str, durable: str
    ) -> JetStreamContext.PullSubscription:
        """Create the consumer, or bring an existing one in line with this configuration."""
        config = ConsumerConfig(
            durable_name=durable,
            filter_subject=subject,
            ack_policy=AckPolicy.EXPLICIT,
            max_deliver=-1,
            ack_wait=60,
        )
        while True:
            try:
                assert self.js
                stream = await self.js.find_stream_name_by_subject(subject)
                # pull_subscribe alone never changes a consumer that already exists.
                await self.js.add_consumer(stream, config)
                return await self.js.pull_subscribe(subject, durable=durable, stream=stream)
            except nats.errors.Error as exc:
                log.warning("consumer.not_ready", subject=subject, error=_text(exc))
                await asyncio.sleep(2)

    async def _handle(
        self, msg: Msg, model: type[Envelope], handler: Handler, subject: str
    ) -> None:
        """Process one message. Never raises, or the consumer would stop for good."""
        try:
            await self._process(msg, model, handler, subject)
        except Exception:  # the answer did not reach NATS; it delivers the message again
            log.warning("event.ack_failed", subject=subject, exc_info=True)

    async def _process(
        self, msg: Msg, model: type[Envelope], handler: Handler, subject: str
    ) -> None:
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
            except PermanentError as exc:
                log.error(
                    "event.rejected",
                    event_id=str(envelope.event_id),
                    stream_id=envelope.stream_id,
                    error=str(exc),
                )
                EVENTS_CONSUMED.labels(self.service, subject, "rejected").inc()
                await msg.term()
                return
            except Exception as exc:
                delivered = msg.metadata.num_delivered
                pause = retry_pause(delivered)
                log.error(
                    "event.handler_failed",
                    event_id=str(envelope.event_id),
                    stream_id=envelope.stream_id,
                    attempt=delivered,
                    retry_in_seconds=pause,
                    error=_text(exc),
                    exc_info=delivered == 1,  # the traceback once is enough
                )
                EVENTS_CONSUMED.labels(self.service, subject, "failed").inc()
                await msg.nak(delay=pause)
                return
            finally:
                EVENT_LATENCY.labels(self.service, subject).observe(time.perf_counter() - start)
            await msg.ack()
            EVENTS_CONSUMED.labels(self.service, subject, "ok").inc()
            log.info("event.handled", event_id=str(envelope.event_id), stream_id=envelope.stream_id)

    # ------------------------------------------------------------------ hints to all replicas

    async def broadcast(self, subject: str, data: bytes = b"") -> None:
        if self.nc is None:
            raise ConnectionError("not connected to NATS")
        await self.nc.publish(subject, data)

    async def listen(self, subject: str, callback: Callable[[Any], None]) -> None:
        """Call `callback(data)` for every broadcast; also after NATS was restarted."""
        if self.nc is None:
            raise ConnectionError("not connected to NATS")

        async def on_message(msg: Msg) -> None:
            callback(msg.data)

        await self.nc.subscribe(subject, cb=on_message)

    async def check(self) -> None:
        """Readiness check."""
        if not (self.js and self.nc and self.nc.is_connected):
            raise RuntimeError("not connected to NATS")

    async def close(self) -> None:
        self._stopping.set()
        tasks = [t for t in (self._starting, *self._tasks) if t]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.nc and self.nc.is_connected:
            await self.nc.drain()
        elif self.nc:
            await self.nc.close()


def _text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _report_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.error("nats.start_failed", error=_text(exc), exc_info=exc)
