import asyncio
import gzip
from datetime import date
from decimal import Decimal

import grpc
import httpx
import pytest

from poraba_common.events import (
    Category,
    CategoryTotal,
    RecipientTotal,
    TransactionsMonthReplaced,
    new_envelope,
)
from poraba_common.resilience import CircuitOpenError
from poraba_common.rpc import create_server, geocoding_pb2_grpc
from poraba_common.rpc import geocoding_pb2 as pb
from reference_ingest.adapters.geoapify import GeoapifyGeocoder
from reference_ingest.adapters.rpc import GeocodingServicer
from reference_ingest.application import (
    CollectRecipients,
    HandleMonthReplaced,
    ImportRecipients,
    ImportState,
    InvalidRegister,
    LoadRegister,
    LocateRecipients,
)
from reference_ingest.config import Settings
from reference_ingest.domain import (
    Location,
    Outcome,
    Place,
    Recipient,
    RegisterPoint,
    Source,
    Status,
    is_organisation,
    known_towns,
    match,
    name_key,
    parse_address,
    place_of,
    street_key,
    street_readings,
)
from reference_ingest.ports import GeocoderRejected, Unmatched

# --------------------------------------------------------------------------- names


@pytest.mark.parametrize(
    "name",
    [
        "NLB D.D.",
        "KOMUNALA KRANJ, D.O.O.",
        "LOCUS, D. O. O. PROSTORSKE",
        "OŠ OTOČEC",
        "BKS BANK AG",
        "INTESA SANPAOLO S.P.A.",
        "ZAVOD ZA ŠPORT",
        "KRAJEVNA SKUPNOST KAMNICA",
        "Občina Hodoš",
    ],
)
def test_organisations_are_recognised(name):
    assert is_organisation(name)


@pytest.mark.parametrize(
    "name",
    [
        "FIZIČNA OSEBA",
        "GORAN MARKOVIĆ S.P.",
        "ACRIS DESIGN STUDIO MIRJAM BIRSA SP",
        "DRUŽBA MIRA NOVAK S. P.",  # the sole trader wins over the word
        "DOLINAR ROBERT",
        "KLEMEN KOŠIR - NOSILEC DOPOLNILNE DEJAVNOSTI NA KMETIJI",
        "MITJA LAMUT - ODVETNIK",
        "NOTARKA DANICA HOJS",
    ],
)
def test_individuals_and_unclear_names_are_not_organisations(name):
    assert not is_organisation(name)


# --------------------------------------------------------------------------- addresses


@pytest.mark.parametrize(
    ("address", "place"),
    [
        ("TRG REPUBLIKE 002, 1000 LJUBLJANA", Place("TRG REPUBLIKE", 2, "", "1000")),
        ("VEROVŠKOVA ULICA 055A", Place("VEROVSKOVA UL", 55, "A")),
        ("LESKOVŠKA CESTA  2/A", Place("LESKOVSKA C", 2, "A")),
        ("BEETHOVNOVA UL.11", Place("BEETHOVNOVA UL", 11)),
        ("CESTA 4. JULIJA 106", Place("C 4 JULIJA", 106)),
        ("SAVINJSKA CESTA 11 A, P.P. 85", Place("SAVINJSKA C", 11, "A")),
        ("6000 KOPER 5", Place("6000 KOPER", 5)),
    ],
)
def test_addresses_of_both_formats_are_parsed(address, place):
    assert parse_address(address) == place


@pytest.mark.parametrize("address", ["", "LJUBLJANA", "FIZIČNA OSEBA", "DAVEK", "A-5082 GRODIG"])
def test_addresses_without_a_house_number_are_not_parsed(address):
    assert parse_address(address) is None


def test_a_renamed_street_is_corrected_with_and_without_the_town():
    new = Place("AMERISKA UL", 2, "", "1000")
    assert parse_address("ŠMARTINSKA CESTA 140, 1000 LJUBLJANA") == new
    assert parse_address("ŠMARTINSKA 140") == new
    assert parse_address("ŠMARTINSKA CESTA 141") != new


def _point(street, number, postcode, post, lat=46.0, suffix="", **kw):
    return RegisterPoint(street_key(street), number, suffix, postcode, post, lat, 14.5, **kw)


def _match(name, address, points, known=()):
    r = Recipient(name, address)
    place = place_of(r)
    keys = {(s, place.number) for s in street_readings(address, place)}
    return match(r, place, [p for p in points if (p.street, p.number) in keys], known)


KERSNIKOVA = [
    _point("Kersnikova ulica", 2, "1000", "Ljubljana", 46.05),
    _point("Kersnikova ulica", 2, "3000", "Celje", 46.23),
]


def test_an_address_with_a_postcode_is_found_only_in_that_town():
    found = _match("X D.O.O.", "KERSNIKOVA UL. 002, 3000 CELJE", KERSNIKOVA)
    assert found == Outcome(Status.LOCATED, Location(46.23, 14.5, Source.REGISTER))
    # Not in this town: the same street elsewhere is no substitute.
    elsewhere = _match("X D.O.O.", "KERSNIKOVA UL. 002, 2000 MARIBOR", KERSNIKOVA)
    assert elsewhere == Outcome(Status.WAITING)


def test_without_a_town_the_street_must_be_clear():
    assert _match("X D.O.O.", "KERSNIKOVA 2", KERSNIKOVA[:1]).location.latitude == 46.05
    assert _match("X D.O.O.", "KERSNIKOVA 2", KERSNIKOVA) == Outcome(Status.NOT_FOUND)
    # An older payment to the same recipient, or the name, says which town it is.
    assert _match("X D.O.O.", "KERSNIKOVA 2", KERSNIKOVA, {"3000"}).location.latitude == 46.23
    named = _match("MESTNA KNJIŽNICA LJUBLJANA", "KERSNIKOVA 2", KERSNIKOVA)
    assert named.location.latitude == 46.05


def test_a_street_may_also_be_a_road():
    points = [
        _point("Vojkova ulica", 19, "5250", "Solkan", 45.97),
        _point("Vojkova ulica", 19, "5280", "Idrija", 46.0),
        _point("Vojkova cesta", 19, "1000", "Ljubljana", 46.07),
    ]
    assert _match("X D.O.O.", "VOJKOVA 19", points) == Outcome(Status.NOT_FOUND)
    named = _match("GASILSKA ZVEZA LJUBLJANA", "VOJKOVA 19", points)
    assert named.location.latitude == 46.07


def test_a_town_checked_by_hand_counts_only_for_that_recipient():
    points = [
        _point("Slovenska cesta", 58, "1000", "Ljubljana", 46.05),
        _point("Slovenska ulica", 58, "9000", "Murska Sobota", 46.66),
    ]
    for address in ("SLOVENSKA 58", "SLOVENSKA CESTA 058"):
        assert _match("OTP BANKA D.D.", address, points).location.latitude == 46.05
    assert _match("X D.O.O.", "SLOVENSKA 58", points) == Outcome(Status.NOT_FOUND)
    # A town in the address wins.
    assert place_of(Recipient("OTP BANKA", "SLOVENSKA 58, 9000 MURSKA SOBOTA")).postcode == "9000"


def test_a_missing_house_number_is_replaced_by_the_one_next_to_it():
    place = place_of(Recipient("NOMAGO D.O.O.", "VOŠNJAKOVA ULICA 3"))
    assert place == Place("VOSNJAKOVA UL", 1, "", "1000")


def test_the_list_checked_by_hand_is_complete():
    towns = [t for same in known_towns().values() for t in same]
    assert len(towns) > 40
    assert all(t.name and t.street and len(t.postcode) == 4 for t in towns)


def test_another_suffix_and_an_unclear_place_are_approximate():
    points = [_point("Lava", 7, "3000", "Celje", suffix="B")]
    assert _match("X D.O.O.", "LAVA 7", points).location.is_approximate
    twice = [_point("Bistriška cesta", 1, "1230", "Domžale", is_ambiguous=True)]
    assert _match("X D.O.O.", "BISTRIŠKA CESTA 1", twice).location.is_approximate


def test_a_street_after_the_place_is_found():
    points = [_point("Gajeva ulica", 58, "1235", "Radomlje")]
    found = _match("X D.O.O.", "PRESERJE,GAJEVA ULICA 0058, 1235 RADOMLJE", points)
    assert found.status is Status.LOCATED


# --------------------------------------------------------------------------- use cases


class FakeRepo:
    """The behaviour of SqlRecipients that the use cases rely on."""

    def __init__(self):
        self.rows: dict[Recipient, Outcome | None] = {}  # None = needs a match
        self.asked: set[Recipient] = set()
        self.requests = 0

    async def add(self, recipients):
        new = [r for r in recipients if r not in self.rows]
        self.rows |= dict.fromkeys(new)
        return len(new)

    async def next_unmatched(self, limit):
        return [
            Unmatched(r, frozenset(), r in self.asked) for r, o in self.rows.items() if o is None
        ][:limit]

    async def save(self, outcomes):
        self.rows |= dict(outcomes)

    async def match_all_again(self):
        self.rows = dict.fromkeys(self.rows)

    async def next_waiting(self):
        for r, o in self.rows.items():
            if o == Outcome(Status.WAITING):
                return r, parse_address(r.address)
        return None

    async def save_answer(self, place, outcome):
        same = [
            r
            for r, o in self.rows.items()
            if o == Outcome(Status.WAITING) and parse_address(r.address) == place
        ]
        self.rows |= dict.fromkeys(same, outcome)
        self.asked |= set(same)
        return len(same)

    async def count_request(self, day):
        self.requests += 1

    async def requests_on(self, day):
        return self.requests

    async def locate(self, recipients):
        return {r: o for r in recipients if (o := self.rows.get(r))}


class FakeRegister:
    def __init__(self, points=(), loaded=True):
        self.points, self.loaded = list(points), loaded

    async def latest(self):
        return object() if self.loaded else None

    async def find(self, places):
        return [p for p in self.points if (p.street, p.number) in set(places)]

    async def replace(self, points, load):
        rows = [p async for p in points]
        self.points = [
            RegisterPoint(s, n, suffix, code, post, lat, lon)
            for code, post, s, n, suffix, lat, lon in rows
        ]
        self.loaded = True
        return len(rows)


class FakeGeocoder:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.asked = answer, error, []

    async def locate(self, recipient, place):
        if self.error:
            raise self.error
        self.asked.append(place)
        return self.answer


FOUND = Outcome(Status.LOCATED, Location(46.5, 15.6, Source.GEOAPIFY))
KNOWN = Recipient("NLB D.D.", "TRG REPUBLIKE 2")
MISSING = Recipient("MARIBORSKA KNJIŽNICA", "ROTOVŠKI TRG 2")
REGISTER = [_point("Trg republike", 2, "1000", "Ljubljana")]


def _worker(repo, register=None, geocoder=None, **kw):
    kw.setdefault("daily_limit", 100)
    return LocateRecipients(repo, register or FakeRegister(REGISTER), geocoder, **kw)


async def test_only_organisations_are_stored_from_an_event():
    repo = FakeRepo()
    handler = HandleMonthReplaced(CollectRecipients(repo, _worker(repo)))
    zero = CategoryTotal(count=0, amount=Decimal(0))
    names = ("NLB D.D.", "GORAN MARKOVIĆ S.P.", "FIZIČNA OSEBA", "DOLINAR ROBERT")
    payload = TransactionsMonthReplaced(
        obcina="061",
        period="2026-11",
        source_sha256="sha",
        payment_count=4,
        gross_amount=Decimal(4),
        totals=dict.fromkeys(Category, zero),
        recipients=[
            RecipientTotal(name=n, address="TRG REPUBLIKE 2", count=1, amount=Decimal(1))
            for n in names
        ],
    )
    event = new_envelope(payload, producer="processing", stream_id="obcina:061:2026-11")
    await handler(event)
    await handler(event)  # redelivery
    assert list(repo.rows) == [KNOWN]


async def test_register_first_and_only_the_rest_goes_to_geoapify():
    repo, geocoder = FakeRepo(), FakeGeocoder(FOUND)
    same_place = Recipient("KNJIŽNICA MARIBOR", "ROTOVŠKI TRG 002")
    await repo.add([KNOWN, MISSING, same_place, Recipient("DAVEK", "LJUBLJANA")])
    worker = _worker(repo, geocoder=geocoder)
    assert await worker.match_new() == 4
    assert repo.rows[KNOWN].location.source is Source.REGISTER
    assert await worker.ask_geocoder() == 1  # one question for both at the same place
    assert repo.rows[MISSING] == repo.rows[same_place] == FOUND
    assert repo.rows[Recipient("DAVEK", "LJUBLJANA")].status is Status.UNSUPPORTED


async def test_without_a_register_everything_waits_and_nothing_is_sent_out():
    repo, geocoder = FakeRepo(), FakeGeocoder(FOUND)
    await repo.add([KNOWN, MISSING])
    worker = _worker(repo, FakeRegister(loaded=False), geocoder)
    assert await worker.match_new() == 0
    assert await worker.ask_geocoder() == 0 and geocoder.asked == []


async def test_daily_limit_and_feature_switch_stop_the_questions():
    repo, geocoder = FakeRepo(), FakeGeocoder(FOUND)
    await repo.add([Recipient("X D.O.O.", f"NEZNANA ULICA {i}") for i in range(1, 6)])
    worker = _worker(repo, geocoder=geocoder, daily_limit=2)
    await worker.match_new()
    worker.set_enabled(False)
    assert await worker.ask_geocoder() == 0
    worker.set_enabled(True)
    assert await worker.ask_geocoder() == 2
    assert await worker.ask_geocoder() == 0
    worker.set_daily_limit(3)
    assert await worker.ask_geocoder() == 1


@pytest.mark.parametrize(
    "error", [CircuitOpenError("open"), GeocoderRejected("401"), httpx.ConnectError("down")]
)
async def test_a_geoapify_outage_loses_nothing(error):
    repo, geocoder = FakeRepo(), FakeGeocoder(FOUND, error)
    await repo.add([MISSING])
    worker = _worker(repo, geocoder=geocoder)
    await worker.match_new()
    assert await worker.ask_geocoder() == 0
    assert repo.rows[MISSING] == Outcome(Status.WAITING)
    geocoder.error = None
    assert await worker.ask_geocoder() == 1


async def test_worker_starts_with_what_is_waiting_and_wakes_up_for_more():
    repo = FakeRepo()
    await repo.add([KNOWN])
    worker = _worker(repo)
    collect = CollectRecipients(repo, worker)
    worker.start()
    try:
        await asyncio.sleep(0.05)
        assert repo.rows[KNOWN].status is Status.LOCATED
        await collect([MISSING])
        await asyncio.sleep(0.05)
        assert repo.rows[MISSING].status is Status.WAITING
    finally:
        await worker.close()


class FakeSource:
    def __init__(self, fails_at=None):
        self.fails_at = fails_at

    async def recipients(self, sifra):
        if sifra == self.fails_at:
            raise httpx.ConnectError("analytics-api is down")
        return [KNOWN, Recipient(f"OBČINA {sifra}", "GLAVNI TRG 1")]


async def test_import_reads_every_municipality_and_can_be_repeated():
    repo, source = FakeRepo(), FakeSource(fails_at="002")
    job = ImportRecipients(source, CollectRecipients(repo, _worker(repo)), ["001", "002"])
    first = job.start()
    await job._task
    assert (first.state, first.done, first.new_recipients) == (ImportState.FAILED, 1, 2)
    source.fails_at = None
    second = job.start()
    await job._task
    assert (second.state, second.done, second.new_recipients) == (ImportState.FINISHED, 2, 1)


# --------------------------------------------------------------------------- register file

HEADER = "postcode,post,street,number,suffix,latitude,longitude\n"
ROW = "1000,Ljubljana,Trg republike,2,,46.050403,14.500917\n"


class FakeStore:
    def __init__(self):
        self.files = {}

    async def put(self, path, data):
        self.files[path] = data


async def test_loading_a_register_archives_it_and_matches_everything_again():
    repo, register, store = FakeRepo(), FakeRegister(loaded=False), FakeStore()
    await repo.add([KNOWN])
    worker = _worker(repo, register)
    load = LoadRegister(store, register, repo, worker, min_rows=1)
    data = gzip.compress((HEADER + ROW).encode())
    result = await load(data, date(2026, 12, 20))
    assert result.row_count == 1 and store.files == {result.blob_path: data}
    await worker.match_new()
    assert repo.rows[KNOWN].location == Location(46.050403, 14.500917, Source.REGISTER)


@pytest.mark.parametrize(
    "data",
    [
        b"not gzip",
        gzip.compress(b"a,b\n1,2\n"),
        gzip.compress((HEADER + ROW).encode()),  # too few rows
        gzip.compress((HEADER + ROW * 50).encode())[:-20],  # cut off
        gzip.compress((HEADER + ROW.replace(",2,", ",two,")).encode()),
    ],
)
async def test_a_broken_register_file_is_rejected(data):
    repo = FakeRepo()
    register = FakeRegister(REGISTER)
    load = LoadRegister(FakeStore(), register, repo, _worker(repo), min_rows=10)
    with pytest.raises(InvalidRegister):
        await load(data, date(2026, 12, 20))
    assert register.points == REGISTER


# --------------------------------------------------------------------------- Geoapify

KEY = "secret-key"
PLACE = Place("ROTOVSKI TRG", 2)


def _result(**kw):
    return {
        "country_code": "si",
        "housenumber": "2",
        "postcode": "2000",
        "result_type": "building",
        "lat": 46.5576,
        "lon": 15.6455,
        "rank": {"confidence": 1},
    } | kw


def _geocoder(handler, **kw):
    settings = Settings(
        database_url="unused",
        blob_connection_string="unused",
        geoapify_api_key=KEY,
        geoapify_min_interval_seconds=0,
        geoapify_retry_attempts=1,
        **kw,
    )
    return GeoapifyGeocoder(settings, httpx.MockTransport(handler))


async def _ask(*results, place=PLACE):
    geocoder = _geocoder(lambda _: httpx.Response(200, json={"results": list(results)}))
    return await geocoder.locate(MISSING, place)


async def test_geoapify_gets_the_key_and_the_address_but_not_the_name():
    seen = []

    def handler(request):
        seen.append(request.url.params)
        return httpx.Response(200, json={"results": [_result()]})

    outcome = await _geocoder(handler).locate(MISSING, PLACE)
    assert outcome == Outcome(Status.LOCATED, Location(46.5576, 15.6455, Source.GEOAPIFY))
    assert seen[0]["apiKey"] == KEY and seen[0]["filter"] == "countrycode:si"
    assert (seen[0]["street"], seen[0]["housenumber"]) == ("ROTOVŠKI TRG", "2")
    assert "KNJIŽNICA" not in str(dict(seen[0]))


async def test_only_sure_and_unique_results_are_accepted():
    not_found = Outcome(Status.NOT_FOUND)
    assert await _ask() == not_found
    assert await _ask(_result(rank={"confidence": 0.5})) == not_found
    assert await _ask(_result(country_code="hr")) == not_found
    assert await _ask(_result(), _result(postcode="3000")) == not_found  # two towns
    in_celje = Place("ROTOVSKI TRG", 2, "", "3000")
    assert await _ask(_result(), place=in_celje) == not_found
    street = _result(result_type="street", housenumber="")
    assert (await _ask(street)).location.is_approximate
    assert not (await _ask(street, _result())).location.is_approximate  # the house wins


@pytest.mark.parametrize(("status", "error"), [(401, GeocoderRejected), (500, httpx.HTTPError)])
async def test_the_key_is_never_in_an_error(status, error):
    with pytest.raises(error) as caught:
        await _geocoder(lambda _: httpx.Response(status)).locate(MISSING, PLACE)
    assert str(status) in str(caught.value) and KEY not in str(caught.value)


async def test_breaker_opens_after_repeated_failures():
    geocoder = _geocoder(lambda _: httpx.Response(503), geoapify_breaker_failure_threshold=2)
    for _ in range(2):
        with pytest.raises(httpx.HTTPStatusError):
            await geocoder.locate(MISSING, PLACE)
    with pytest.raises(CircuitOpenError):
        await geocoder.locate(MISSING, PLACE)


def test_the_key_is_masked_in_the_settings():
    settings = Settings(database_url="x", blob_connection_string="x", geoapify_api_key=KEY)
    assert KEY not in str(settings.safe_dump())


# --------------------------------------------------------------------------- gRPC


async def test_grpc_answers_in_the_order_of_the_request():
    repo = FakeRepo()
    here = Outcome(Status.LOCATED, Location(46.05, 14.5, Source.REGISTER, True))
    repo.rows = {KNOWN: here, MISSING: Outcome(Status.WAITING)}
    server = await create_server("reference-ingest", "127.0.0.1:50951")
    geocoding_pb2_grpc.add_GeocodingServicer_to_server(GeocodingServicer(repo), server)
    await server.start()
    try:
        async with grpc.aio.insecure_channel("127.0.0.1:50951") as channel:
            stub = geocoding_pb2_grpc.GeocodingStub(channel)
            wanted = [
                pb.Recipient(name="NEZNAN D.O.O.", address="X 1"),
                pb.Recipient(name=KNOWN.name, address=KNOWN.address),
                pb.Recipient(name=MISSING.name, address=MISSING.address),
            ]
            answer = await stub.Locate(pb.LocateRequest(recipients=wanted), timeout=5)
            unknown, located, waiting = answer.locations
            assert unknown.status == pb.STATUS_UNKNOWN
            assert (located.status, located.latitude) == (pb.STATUS_LOCATED, 46.05)
            assert located.source == pb.SOURCE_REGISTER and located.is_approximate
            assert waiting.status == pb.STATUS_WAITING

            with pytest.raises(grpc.aio.AioRpcError) as caught:
                await stub.Locate(pb.LocateRequest(recipients=wanted[:1] * 1001), timeout=5)
            assert caught.value.code() is grpc.StatusCode.INVALID_ARGUMENT
    finally:
        await server.stop(None)


def test_name_key_ignores_punctuation():
    assert name_key("Komunala Kranj, d.o.o.") == name_key("KOMUNALA KRANJ D.O.O.")
