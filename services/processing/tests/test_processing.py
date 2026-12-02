import io
import uuid
from datetime import UTC, datetime

from openpyxl import Workbook

from poraba_common.events import MonthFetched, SourceFileReceived, new_envelope
from processing.application import HandleMonthFetched
from processing.domain import StoredEvent, apply_month_status
from processing.parsing import count_data_rows


def _xlsx(rows: int) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["datum", "prejemnik", "znesek"])
    for i in range(rows):
        ws.append(["2024-01-05", f"Dobavitelj {i}", 100.0 + i])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _received(version: int, sha: str, rows: int) -> StoredEvent:
    p = SourceFileReceived(
        obcina="061", period="2024-01", blob_path=f"p/{sha}", sha256=sha, row_count=rows
    )
    return StoredEvent(
        seq=version,
        event_id=uuid.uuid4(),
        stream_id="obcina:061:2024-01",
        version=version,
        event_type=p.event_type,
        schema_version=p.schema_version,
        payload=p.model_dump(mode="json"),
        metadata={},
        occurred_at=datetime(2024, 2, version, tzinfo=UTC),
    )


def _ujp_xlsx(rows: int) -> bytes:
    """Same layout as a real TZIJZ export: 3 info rows, a blank row, header, payments."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Podatki"
    ws.append(["Datum od", datetime(2016, 1, 1)])
    ws.append(["Datum do", datetime(2016, 1, 31)])
    ws.append(["Plačnik", "73790141", "OBČINA HODOŠ"])
    ws.append([])
    ws.append(["#", "DATUM", "ZNESEK", "VALUTA", "RAČUN", "PREJEMNIK", "SEDEŽ", "NAMEN"])
    for i in range(rows):
        ws.append([i + 1, datetime(2016, 1, 4), 10.5, "EUR", "SI56...", "X D.O.O.", "Y", "Z"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_count_data_rows_skips_header():
    assert count_data_rows(_xlsx(3)) == 3
    assert count_data_rows(_xlsx(0)) == 0


def test_count_data_rows_real_ujp_layout():
    assert count_data_rows(_ujp_xlsx(132)) == 132
    assert count_data_rows(_ujp_xlsx(0)) == 0


def test_projection_tracks_latest_file():
    s = apply_month_status(None, _received(1, "aaa", 10))
    s = apply_month_status(s, _received(2, "bbb", 12))
    assert (s.files_received, s.sha256, s.row_count, s.stream_version) == (2, "bbb", 12, 2)


def test_replay_equals_live_state():
    events = [_received(i, f"sha{i}", i * 10) for i in range(1, 6)]
    live = None
    for e in events:
        live = apply_month_status(live, e)
    replayed = None
    for e in list(events):
        replayed = apply_month_status(replayed, e)
    assert replayed == live


class FakeRaw:
    async def get(self, path):
        return _xlsx(4)


class FakeStore:
    def __init__(self):
        self.events = []

    async def has_caused(self, causation_id, event_type):
        return any(
            e.causation_id == causation_id and e.event_type == event_type for e in self.events
        )

    async def append(self, envelope):
        self.events.append(envelope)
        return _received(len(self.events), envelope.payload.sha256, envelope.payload.row_count)


async def test_handler_is_idempotent_on_redelivery():
    incoming = new_envelope(
        MonthFetched(
            obcina="061",
            period="2024-01",
            blob_path="061/2024-01/x.xlsx",
            sha256="x",
            size_bytes=1,
            source_url="http://mock",
            fetched_at=datetime.now(UTC),
        ),
        producer="tzijz-ingest",
        stream_id="obcina:061:2024-01",
    )
    store = FakeStore()
    handler = HandleMonthFetched(FakeRaw(), store, "processing")
    first = await handler(incoming)
    second = await handler(incoming)
    assert first is not None and second is None
    assert len(store.events) == 1
    assert store.events[0].payload.row_count == 4
    assert store.events[0].causation_id == incoming.event_id
    assert store.events[0].correlation_id == incoming.correlation_id
