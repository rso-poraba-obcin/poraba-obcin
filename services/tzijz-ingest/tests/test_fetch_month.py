import asyncio
import io
import zipfile

import pytest

from poraba_common.reference import default as municipalities
from poraba_common.resilience import CircuitOpenError
from tzijz_ingest.adapters.ujp import UjpSource
from tzijz_ingest.application import (
    Backfill,
    BackfillState,
    DownloadsPaused,
    FetchMonth,
    months_between,
)
from tzijz_ingest.config import Settings
from tzijz_ingest.domain import Fetch, FetchStatus, MonthKey, RawFile, content_sha256
from tzijz_ingest.ports import SourceNotFound

KEY = MonthKey("061", "2024-01")


class FakeSource:
    def __init__(self, data: bytes | None) -> None:
        self.data = data

    def url_for(self, key):
        return f"http://ujp/{key.obcina}/{key.period}.xlsx"

    async def download(self, key):
        if self.data is None:
            raise SourceNotFound(self.url_for(key))
        return RawFile(self.data, self.url_for(key))


class FakeStore:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def put(self, path, data):
        self.blobs[path] = data


class FakeRepo:
    def __init__(self) -> None:
        self.rows: dict[int, Fetch] = {}

    async def add(self, fetch):
        fetch.id = len(self.rows) + 1
        self.rows[fetch.id] = fetch
        return fetch

    async def update(self, fetch):
        self.rows[fetch.id] = fetch

    async def last_published(self, key):
        done = [f for f in self.rows.values() if f.key == key and f.status is FetchStatus.PUBLISHED]
        return done[-1] if done else None

    async def get(self, fetch_id):
        return self.rows.get(fetch_id)

    async def list(self, obcina, period, limit):
        return list(self.rows.values())[:limit]


class FakeEvents:
    def __init__(self, fail: bool = False) -> None:
        self.published = []
        self.fail = fail

    async def month_fetched(self, key, payload):
        if self.fail:
            raise ConnectionError("nats down")
        self.published.append(payload)


def _uc(data=b"xlsx-v1", events=None):
    store, repo, events = FakeStore(), FakeRepo(), events or FakeEvents()
    return FetchMonth(FakeSource(data), store, repo, events), store, repo, events


async def test_new_file_is_stored_and_published():
    uc, store, _, events = _uc()
    fetch = await uc(KEY)
    assert fetch.status is FetchStatus.PUBLISHED
    assert list(store.blobs) == [fetch.blob_path]
    assert events.published[0].sha256 == fetch.sha256


async def test_same_file_twice_is_unchanged():
    uc, _, _, events = _uc()
    await uc(KEY)
    second = await uc(KEY)
    assert second.status is FetchStatus.UNCHANGED
    assert len(events.published) == 1


async def test_changed_file_is_published_again():
    uc, _, _, events = _uc()
    await uc(KEY)
    uc.source.data = b"xlsx-v2"
    assert (await uc(KEY)).status is FetchStatus.PUBLISHED
    assert len(events.published) == 2


async def test_missing_month_is_not_found():
    uc, store, _, events = _uc(data=None)
    assert (await uc(KEY)).status is FetchStatus.NOT_FOUND
    assert not store.blobs
    assert not events.published


async def test_publish_failure_leaves_stored_and_retries_next_time():
    uc, _, repo, events = _uc(events=FakeEvents(fail=True))
    with pytest.raises(ConnectionError):
        await uc(KEY)
    assert repo.rows[1].status is FetchStatus.STORED
    events.fail = False
    assert (await uc(KEY)).status is FetchStatus.PUBLISHED


async def test_resend_announces_the_latest_file_without_downloading():
    uc, _store, _repo, events = _uc(b"v1")
    assert await uc.resend(KEY) is None  # nothing published yet
    await uc(KEY)
    uc.source.data = b"v2"
    latest = await uc(KEY)
    uc.source.data = None  # a download would now fail
    assert (await uc.resend(KEY)).id == latest.id
    assert events.published[-1] == events.published[-2]


def test_month_key_validation():
    with pytest.raises(ValueError):
        MonthKey("61", "2024-01")
    with pytest.raises(ValueError):
        MonthKey("061", "2024-13")


# --------------------------------------------------------------------------- real source + backfill

REAL_TEMPLATE = "{base}/RPU/zdijz/Excel.aspx?DatumOd={date_from}&DatumDo={date_to}&Davcna={davcna}"


def _zip(content: bytes, date_time: tuple) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(zipfile.ZipInfo("xl/sheet1.xml", date_time=date_time), content)
    return buf.getvalue()


def test_content_hash_ignores_zip_timestamps():
    a = _zip(b"<rows/>", (2026, 12, 2, 10, 0, 0))
    b = _zip(b"<rows/>", (2026, 12, 2, 11, 30, 0))
    assert a != b
    assert content_sha256(a) == content_sha256(b)
    assert content_sha256(a) != content_sha256(_zip(b"<rows>1</rows>", (2026, 12, 2, 10, 0, 0)))


def test_month_key_bounds():
    assert MonthKey("061", "2016-02").last_day.day == 29  # leap year
    assert MonthKey("061", "2016-12").first_day.isoformat() == "2016-12-01"


def test_months_between():
    assert months_between("2016-11", "2017-02") == ["2016-11", "2016-12", "2017-01", "2017-02"]
    assert months_between("2016-01", "2016-12")[-1] == "2016-12"


def test_municipality_mapping_is_complete():
    m = municipalities()
    assert len(m) == 212
    assert len({x.davcna for x in m.all()}) == 212
    assert m.get("061").davcna == "67593321"  # Ljubljana


async def test_real_ujp_url():
    settings = Settings.model_construct(
        ujp_base_url="https://storitve.ujp.gov.si", ujp_url_template=REAL_TEMPLATE
    )
    src = UjpSource(settings, municipalities())
    try:
        assert src.url_for(MonthKey("061", "2016-02")) == (
            "https://storitve.ujp.gov.si/RPU/zdijz/Excel.aspx"
            "?DatumOd=01.02.2016&DatumDo=29.02.2016&Davcna=67593321"
        )
    finally:
        await src.close()


# --------------------------------------------------------------------------- backfill


def _backfill(source=None):
    repo = FakeRepo()
    uc = FetchMonth(source or FakeSource(b"data"), FakeStore(), repo, FakeEvents())
    return Backfill(uc, repo, breaker_wait_seconds=0.01, max_breaker_waits=2), repo


async def _wait(bf: Backfill, job_id: int):
    for _ in range(500):
        if bf.get(job_id).state is not BackfillState.RUNNING:
            return bf.get(job_id)
        await asyncio.sleep(0.01)
    raise AssertionError("backfill did not finish")


async def test_backfill_fetches_every_month_and_resumes():
    bf, _ = _backfill()
    job = await _wait(bf, bf.start("2016-01", "2016-03", ["061", "052"]).id)
    assert job.state is BackfillState.FINISHED
    assert (job.total, job.done, job.counts["published"]) == (6, 6, 6)

    again = await _wait(bf, bf.start("2016-01", "2016-03", ["061", "052"]).id)
    assert again.counts["skipped"] == 6  # already published -> resume skips them


async def test_backfill_records_failures_and_continues():
    class Broken(FakeSource):
        async def download(self, key):
            raise ValueError("not an xlsx")

    bf, repo = _backfill(Broken(b""))
    job = await _wait(bf, bf.start("2016-01", "2016-02", ["061"]).id)
    assert job.state is BackfillState.FINISHED
    assert job.counts[FetchStatus.FAILED.value] == 2
    assert job.failures[0]["obcina"] == "061"
    assert all(f.status is FetchStatus.FAILED for f in repo.rows.values())


async def test_backfill_waits_for_open_breaker_then_aborts():
    class Down(FakeSource):
        async def download(self, key):
            raise CircuitOpenError("circuit 'ujp' is open")

    bf, _ = _backfill(Down(b""))
    job = await _wait(bf, bf.start("2016-01", "2016-01", ["061"]).id)
    assert job.state is BackfillState.FAILED
    assert "CircuitOpenError" in job.error


async def test_only_one_backfill_at_a_time():
    bf, _ = _backfill()
    first = bf.start("2016-01", "2016-12", ["061"])
    with pytest.raises(Exception, match="still running"):
        bf.start("2016-01", "2016-01", ["061"])
    await bf.cancel(first.id)
    assert bf.get(first.id).state is BackfillState.CANCELLED


# --------------------------------------------------------------------------- feature switch


async def test_single_download_is_rejected_while_switched_off():
    repo = FakeRepo()
    uc = FetchMonth(FakeSource(b"x"), FakeStore(), repo, FakeEvents(), enabled=asyncio.Event())
    with pytest.raises(DownloadsPaused):
        await uc(KEY)
    assert not repo.rows  # nothing was started


async def test_backfill_pauses_while_switched_off_and_continues():
    enabled = asyncio.Event()
    repo = FakeRepo()
    uc = FetchMonth(FakeSource(b"x"), FakeStore(), repo, FakeEvents(), enabled=enabled)
    bf = Backfill(uc, repo, breaker_wait_seconds=0.01)
    job = bf.start("2016-01", "2016-03", ["061"])
    await asyncio.sleep(0.05)
    assert (job.state, job.paused, job.done) == (BackfillState.RUNNING, True, 0)

    enabled.set()
    await _wait(bf, job.id)
    assert (job.state, job.paused, job.counts["published"]) == (BackfillState.FINISHED, False, 3)
    assert not job.failures


async def test_paused_backfill_can_be_cancelled():
    repo = FakeRepo()
    uc = FetchMonth(FakeSource(b"x"), FakeStore(), repo, FakeEvents(), enabled=asyncio.Event())
    bf = Backfill(uc, repo, breaker_wait_seconds=0.01)
    job = bf.start("2016-01", "2016-01", ["061"])
    await asyncio.sleep(0.03)
    await bf.cancel(job.id)
    assert (job.state, job.paused) == (BackfillState.CANCELLED, False)
