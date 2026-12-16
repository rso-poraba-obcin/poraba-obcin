from datetime import UTC, datetime

from poraba_common import context
from poraba_common.events import Envelope, MonthFetched, SourceFileReceived, new_envelope


def _fetched() -> MonthFetched:
    return MonthFetched(
        obcina="061",
        period="2024-03",
        blob_path="061/2024-03/abc.xlsx",
        sha256="abc",
        size_bytes=10,
        source_url="http://mock/061/2024-03.xlsx",
        fetched_at=datetime.now(UTC),
    )


def test_envelope_roundtrip_keeps_typed_payload():
    env = new_envelope(_fetched(), producer="tzijz-ingest", stream_id="obcina:061:2024-03")
    parsed = Envelope[MonthFetched].model_validate_json(env.model_dump_json())
    assert parsed == env
    assert isinstance(parsed.payload, MonthFetched)
    assert parsed.subject == "tzijz.month.fetched"


def test_caused_event_inherits_correlation_and_tenant():
    with context.bound("corr-1", "tenant-a"):
        first = new_envelope(_fetched(), producer="a", stream_id="s")
    second = new_envelope(
        SourceFileReceived(obcina="061", period="2024-03", blob_path="p", sha256="x", row_count=1),
        producer="b",
        stream_id="s",
        caused_by=first,
    )
    assert second.correlation_id == "corr-1"
    assert second.tenant_id == "tenant-a"
    assert second.causation_id == first.event_id


def test_consumers_ignore_unknown_fields():
    env = new_envelope(_fetched(), producer="x", stream_id="s")
    data = env.model_dump(mode="json")
    data["payload"]["added_in_v2"] = True
    data["new_meta"] = 1
    assert Envelope[MonthFetched].model_validate(data).payload.obcina == "061"
