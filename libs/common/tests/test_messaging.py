import asyncio
from types import SimpleNamespace

import pytest

from poraba_common.events import Envelope, SourceFileReceived, new_envelope
from poraba_common.messaging import EventBus, PermanentError, retry_pause

EVENT = SourceFileReceived.event_type
MODEL = Envelope[SourceFileReceived]


class FakeMsg:
    def __init__(self, data: bytes, delivered: int = 1, *, nats_down: bool = False) -> None:
        self.data = data
        self.metadata = SimpleNamespace(num_delivered=delivered)
        self.nats_down = nats_down
        self.answer = None

    async def _reply(self, answer) -> None:
        if self.nats_down:
            raise ConnectionError("connection closed")
        self.answer = answer

    async def ack(self) -> None:
        await self._reply("ack")

    async def term(self) -> None:
        await self._reply("term")

    async def nak(self, delay) -> None:
        await self._reply(("nak", delay))


def _data() -> bytes:
    payload = SourceFileReceived(
        obcina="061", period="2024-03", blob_path="p", sha256="x", row_count=1
    )
    return new_envelope(payload, producer="t", stream_id="s").model_dump_json().encode()


async def _handle(msg: FakeMsg, error: Exception | None = None) -> None:
    async def handler(_envelope) -> None:
        if error:
            raise error

    await EventBus("nats://unused", "test")._handle(msg, MODEL, handler, EVENT)


async def test_handled_event_is_acknowledged():
    msg = FakeMsg(_data())
    await _handle(msg)
    assert msg.answer == "ack"


@pytest.mark.parametrize("delivered", [1, 10, 5000])
async def test_temporary_failure_is_retried_however_long_it_lasts(delivered):
    msg = FakeMsg(_data(), delivered)
    await _handle(msg, ConnectionError("database down"))
    assert msg.answer == ("nak", retry_pause(delivered))


async def test_permanent_failure_and_unreadable_event_are_not_retried():
    broken_file, unreadable = FakeMsg(_data()), FakeMsg(b"not json")
    await _handle(broken_file, PermanentError("not an XLSX file"))
    await _handle(unreadable)
    assert broken_file.answer == unreadable.answer == "term"


async def test_lost_connection_does_not_stop_the_consumer():
    await _handle(FakeMsg(_data(), nats_down=True))
    await _handle(FakeMsg(_data(), nats_down=True), ConnectionError("database down"))


def test_pause_grows_to_a_minute():
    assert [retry_pause(n) for n in (1, 2, 5, 6, 100000)] == [2, 4, 32, 60, 60]


async def test_service_runs_while_nats_is_unreachable():
    bus = EventBus("nats://127.0.0.1:1", "test", connect_timeout=0.2)
    called = False

    async def on_connected() -> None:
        nonlocal called
        called = True

    bus.start(on_connected)
    await asyncio.sleep(0.1)
    assert not called
    with pytest.raises(RuntimeError):
        await bus.check()
    with pytest.raises(ConnectionError):
        await bus.publish(MODEL.model_validate_json(_data()))
    await asyncio.wait_for(bus.close(), 5)
