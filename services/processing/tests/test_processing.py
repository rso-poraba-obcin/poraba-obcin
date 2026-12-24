import io
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook

from poraba_common.events import (
    Category,
    MonthFetched,
    SourceFileReceived,
    TransactionsMonthReplaced,
    new_envelope,
)
from poraba_common.messaging import PermanentError
from processing.application import HandleMonthFetched, ProcessMonth
from processing.classification import Classifier
from processing.domain import StoredEvent, apply_month_status
from processing.parsing import ParseError, Payment, parse_payments
from processing.transactions import categorize, summarize

HEADER = ["#", "DATUM", "ZNESEK", "VALUTA", "RAČUN", "PREJEMNIK", "SEDEŽ", "NAMEN"]
SUPPLIER = ("SI56...", "KOMUNALA D.O.O.", "CESTA 1, 4000 KRANJ", "PLAČILO DOBAVITELJEM")


def _ujp_xlsx(rows: list[tuple], payer: str = "OBČINA HODOŠ") -> bytes:
    """Same layout as a real TZIJZ export: 3 info rows, a blank row, header, payments.
    Each row: (amount, account, recipient, address, purpose)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Podatki"
    ws.append(["Datum od", datetime(2016, 1, 1)])
    ws.append(["Datum do", datetime(2016, 1, 31)])
    ws.append(["Plačnik", "73790141", payer])
    ws.append([])
    ws.append(HEADER)
    for i, (amount, account, recipient, address, purpose) in enumerate(rows, start=1):
        ws.append([i, datetime(2016, 1, 4), amount, "EUR", account, recipient, address, purpose])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _payment(recipient: str, purpose: str = "PLAČILO DOBAVITELJEM", amount="10.00") -> Payment:
    return Payment(1, date(2016, 1, 4), Decimal(amount), "EUR", "x", recipient, "", purpose)


# --------------------------------------------------------------------------- parsing


def test_parse_real_layout():
    parsed = parse_payments(_ujp_xlsx([(1688.28, *SUPPLIER), (0.1, *SUPPLIER)]))
    assert (parsed.payer_tax_number, parsed.payer_name) == ("73790141", "OBČINA HODOŠ")
    assert [p.amount for p in parsed.payments] == [Decimal("1688.28"), Decimal("0.10")]
    assert parsed.payments[0].paid_on == date(2016, 1, 4)
    assert parsed.payments[0].recipient == "KOMUNALA D.O.O."


def test_parse_month_without_payments():
    assert parse_payments(_ujp_xlsx([])).payments == []


def test_parse_rejects_unknown_file():
    wb = Workbook()
    wb.active.append(["something", "else"])
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ParseError):
        parse_payments(buf.getvalue())


# --------------------------------------------------------------------------- classification


@pytest.mark.parametrize(
    ("recipient", "purpose", "expected"),
    [
        ("PDP - PRORAČUN DRŽAVE", "PLAČILO DAVKOV", Category.TAX),
        ("PDP - ZPIZ", "PLAČILO ZAVAROVANJA DELAVCA", Category.TAX),
        ("FURS - PREHODNI PODRAČUN DAVČNA IZV", "PLAČILO DAVKOV", Category.TAX),
        ("FIZIČNA OSEBA", "IZPLAČILO PLAČ", Category.SALARY),
        ("FIZIČNA OSEBA", "PLAČE", Category.SALARY),
        ("FIZIČNA OSEBA", "PLAČILO SOCIALNE POMOČI", Category.SPENDING),
        ("OBČINA RIBNICA", "PRENOS SREDSTEV", Category.OWN),
        ("OBČINA RIBNICA-PRORAČUN", "DRUGI NAMENI PLAČILA", Category.OWN),
        ("OBČINA RIBNICA - REŽIJSKI OBRAT", "DRUGI NAMENI PLAČILA", Category.OWN),
        ("OBČINA RIBNICA, KS DOLENJA VAS", "DRUGI NAMENI PLAČILA", Category.OWN),
        ("NLB D.D.", "DEPOZIT", Category.OWN),
        ("BKS BANK AG", "PRENOS SREDSTEV MED RAČUNI STRANKE", Category.OWN),
        ("OBČINA RIBNICA NA POHORJU", "DRUGI NAMENI PLAČILA", Category.SPENDING),
        ("KOMUNALA D.O.O.", "PLAČILO DOBAVITELJEM", Category.SPENDING),
    ],
)
def test_classification_rules(recipient, purpose, expected):
    assert Classifier("OBČINA RIBNICA")(_payment(recipient, purpose)) is expected


@pytest.mark.parametrize(
    ("account", "purpose", "expected"),
    [
        ("SI56011007777000059", "DRUGO", Category.OWN),
        ("SI56 0110 0777 7000 059", "ODPLAČILO POSOJILA", Category.OWN),
        ("SI56011007777000059", "PLAČILO OBRESTI", Category.SPENDING),
        ("SI56011006300109972", "DRUGO", Category.SPENDING),  # another account of the state
    ],
)
def test_money_kept_at_the_treasury_is_not_spent(account, purpose, expected):
    payment = replace(_payment("ZAKLADNIŠKI PODRAČUN DRŽAVE", purpose), account=account)
    assert Classifier("OBČINA RIBNICA")(payment) is expected


def test_summary_totals_and_recipients():
    data = _ujp_xlsx(
        [
            (100.0, *SUPPLIER),
            (50.5, *SUPPLIER),
            (999.0, "Fizična oseba", "FIZIČNA OSEBA", "FIZIČNA OSEBA", "IZPLAČILO PLAČ"),
            (7.0, "SI56...", "PDP - ZZZS", "MIKLOŠIČEVA", "PLAČILO DAVKOV"),
            (300.0, "SI56...", "ELEKTRO D.D.", "X", "PLAČILO ELEKTRIČNE ENERGIJE"),
        ]
    )
    s = summarize("161", "2016-01", "sha", categorize(parse_payments(data)))
    assert s.payment_count == 5
    assert s.gross_amount == Decimal("1456.50")
    assert s.totals[Category.SPENDING].amount == Decimal("450.50")
    assert s.totals[Category.SALARY].count == 1
    assert s.totals[Category.TAX].amount == Decimal("7.00")
    assert s.totals[Category.OWN].count == 0
    assert [(r.name, r.count, r.amount) for r in s.recipients] == [
        ("ELEKTRO D.D.", 1, Decimal("300.00")),
        ("KOMUNALA D.O.O.", 2, Decimal("150.50")),
    ]
    # the published JSON keeps amounts exact (strings, not floats)
    assert TransactionsMonthReplaced.model_validate_json(s.model_dump_json()) == s


# --------------------------------------------------------------------------- projection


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


# --------------------------------------------------------------------------- handler


class FakeRaw:
    async def get(self, path):
        return _ujp_xlsx([(100.0, *SUPPLIER), (5.0, "x", "PDP - ZZZS", "y", "PLAČILO DAVKOV")])


class FakeStore:
    def __init__(self):
        self.events = []
        self.steps_run = 0

    async def has_caused(self, causation_id, event_type):
        return await self.find_caused(causation_id, event_type) is not None

    async def find_caused(self, causation_id, event_type):
        for i, e in enumerate(self.events, start=1):
            if e.causation_id == causation_id and e.event_type == event_type:
                return StoredEvent(
                    seq=i,
                    event_id=e.event_id,
                    stream_id=e.stream_id,
                    version=i,
                    event_type=e.event_type,
                    schema_version=e.schema_version,
                    payload=e.payload.model_dump(mode="json"),
                    metadata=e.model_dump(
                        mode="json",
                        include={"producer", "correlation_id", "causation_id", "tenant_id"},
                    ),
                    occurred_at=e.occurred_at,
                )
        return None

    async def append_many(self, envelopes, also=None):
        self.events.extend(envelopes)
        if also:
            await also(None)
        return []

    async def latest_sources(self, period_prefix=None, obcina=None):
        return []


class FakeBus:
    def __init__(self, fail=False):
        self.published = []
        self.fail = fail

    async def publish(self, envelope):
        if self.fail:
            raise ConnectionError("nats down")
        self.published.append(envelope)


def _incoming():
    return new_envelope(
        MonthFetched(
            obcina="161",
            period="2016-01",
            blob_path="161/2016-01/x.xlsx",
            sha256="x",
            size_bytes=1,
            source_url="http://mock",
            fetched_at=datetime.now(UTC),
        ),
        producer="tzijz-ingest",
        stream_id="obcina:161:2016-01",
    )


def _handler(bus):
    store = FakeStore()
    blocks = []

    def replace_payments(obcina, period, items):
        async def step(_session):
            blocks.append((obcina, period, len(items)))
            store.steps_run += 1

        return step

    process = ProcessMonth(FakeRaw(), store, bus, replace_payments, "processing")
    return HandleMonthFetched(process, store, bus), store, blocks


async def test_handler_stores_events_replaces_block_and_publishes():
    bus = FakeBus()
    handler, store, blocks = _handler(bus)
    incoming = _incoming()
    await handler(incoming)
    assert [e.event_type for e in store.events] == [
        SourceFileReceived.event_type,
        TransactionsMonthReplaced.event_type,
    ]
    assert blocks == [("161", "2016-01", 2)]
    (published,) = bus.published
    assert published.payload.totals[Category.SPENDING].amount == Decimal("100.00")
    assert published.payload.totals[Category.TAX].amount == Decimal("5.00")
    assert published.causation_id == incoming.event_id
    assert published.correlation_id == incoming.correlation_id


async def test_redelivery_republishes_instead_of_reprocessing():
    bus = FakeBus(fail=True)
    handler, store, blocks = _handler(bus)
    incoming = _incoming()
    with pytest.raises(ConnectionError):  # committed, but publishing failed -> NAK
        await handler(incoming)
    bus.fail = False
    await handler(incoming)  # redelivery
    assert len(store.events) == 2 and len(blocks) == 1  # nothing processed twice
    (published,) = bus.published
    assert published.event_id == store.events[1].event_id  # same id -> JetStream dedup


async def test_broken_file_is_a_permanent_failure_but_unreachable_storage_is_not():
    handler, store, _ = _handler(FakeBus())

    async def broken_file(_path):
        return b"not an xlsx file"

    async def storage_down(_path):
        raise ConnectionError("blob storage unreachable")

    handler.process.raw.get = broken_file
    with pytest.raises(PermanentError, match="BadZipFile"):
        await handler(_incoming())
    handler.process.raw.get = storage_down
    with pytest.raises(ConnectionError):
        await handler(_incoming())
    assert store.events == []
