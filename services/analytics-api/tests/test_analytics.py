from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import ClassVar

from fastapi.testclient import TestClient

from analytics_api import api
from analytics_api.application import ApplyMonthReplaced, CountConstruction
from analytics_api.cache import ResponseCache
from analytics_api.domain import (
    Location,
    MonthTotals,
    MunicipalityTotals,
    RecipientSpending,
    Residents,
    Totals,
    YearCoverage,
    YearSpending,
)
from poraba_common.api import create_app
from poraba_common.config import ServiceSettings
from poraba_common.events import (
    Category,
    CategoryTotal,
    RecipientTotal,
    TransactionsMonthReplaced,
    new_envelope,
)
from poraba_common.reference import default as municipalities
from poraba_common.resilience import CircuitOpenError


def _event(period="2016-01", occurred_at=None, spending="100.00"):
    payload = TransactionsMonthReplaced(
        obcina="161",
        period=period,
        source_sha256="sha",
        payment_count=3,
        gross_amount=Decimal("150.00"),
        totals={
            Category.SPENDING: CategoryTotal(count=2, amount=Decimal(spending)),
            Category.SALARY: CategoryTotal(count=1, amount=Decimal("50.00")),
            Category.TAX: CategoryTotal(count=0, amount=Decimal("0.00")),
            Category.OWN: CategoryTotal(count=0, amount=Decimal("0.00")),
        },
        recipients=[
            RecipientTotal(name="A D.O.O.", address="X", count=2, amount=Decimal(spending))
        ],
    )
    env = new_envelope(payload, producer="processing", stream_id=f"obcina:161:{period}")
    return env.model_copy(update={"occurred_at": occurred_at}) if occurred_at else env


class FakeWriter:
    """Mimics SqlAnalytics.apply_month: newest event per month wins."""

    def __init__(self):
        self.months = {}

    async def apply_month(self, envelope):
        key = (envelope.payload.obcina, envelope.payload.period)
        current = self.months.get(key)
        if current is not None and current.occurred_at > envelope.occurred_at:
            return False
        self.months[key] = envelope
        return True


async def test_handler_applies_and_ignores_stale_events():
    writer = FakeWriter()
    handler = ApplyMonthReplaced(writer)
    now = datetime.now(UTC)
    newer = _event(occurred_at=now, spending="120.00")
    older = _event(occurred_at=now - timedelta(minutes=5), spending="90.00")
    assert await handler(newer) is True
    assert await handler(older) is False  # arrived late: ignored
    assert await handler(newer) is True  # redelivery: same state again
    assert writer.months[("161", "2016-01")].payload.totals[Category.SPENDING].amount == Decimal(
        "120.00"
    )


def test_event_roundtrip_keeps_exact_amounts():
    e = _event()
    back = type(e).model_validate_json(e.model_dump_json())
    assert back.payload.totals[Category.SPENDING].amount == Decimal("100.00")


# --------------------------------------------------------------------------- API


def _t(spending: str, months: int = 1) -> Totals:
    return Totals(
        months, 10, Decimal("200"), Decimal(spending), Decimal("50"), Decimal("30"), Decimal("20")
    )


class FakeRepo:
    async def years(self):
        return [YearCoverage(2016, 2, _t("100"))]

    async def municipalities(self, year):
        return [MunicipalityTotals("161", _t("100", 12)), MunicipalityTotals("061", _t("900", 12))]

    async def months(self, obcina, year):
        if obcina != "161":
            return []
        return [MonthTotals("2016-01", _t("60")), MonthTotals("2016-02", _t("40"))]

    async def recipients(self, obcina, year, limit, month=None):
        amount = Decimal("75") if month is None else Decimal("30")
        return [RecipientSpending("A D.O.O.", "X", 3, amount, 2)][:limit]

    async def recipients_by_address(self, obcina, year, limit, month=None):
        rows = [
            ("A D.O.O.", "X 1", Decimal("30")),
            ("FIZIČNA OSEBA", "", Decimal("25")),
            ("B D.D.", "X 1", Decimal("20.10")),
            ("A D.O.O.", "X 2", Decimal("5")),
        ]
        return rows[:limit]

    async def yearly_spending(self):
        def year(obcina, year, spending, construction, before=(None, None)):
            now = (Decimal(spending), Decimal(construction))
            return YearSpending(obcina, year, 12, *now, *now, *before)

        ten = (Decimal(100), Decimal(10))
        return [
            year("001", 2021, 100, 10),
            year("001", 2022, 100, 10, ten),
            year("161", 2021, 100, 10),
            year("161", 2022, 150, 40, ten),
            year("061", 2021, 100, 10),
            year("061", 2022, 120, 20, ten),
        ]

    async def recipient_addresses(self, obcina):
        return [("A D.O.O.", "X 1"), ("A D.O.O.", "X 2")]


class FakeLocations:
    """X 1 and X 2 are known, the rest is not."""

    error = None
    calls = 0

    async def locate(self, recipients):
        self.calls += 1
        if self.error:
            raise self.error
        known = {
            "X 1": Location(46.05, 14.5, "register", False),
            "X 2": Location(46.55, 15.64, "geoapify", True),
        }
        return [known.get(address) for _, address in recipients]


class FakePopulation:
    numbers: ClassVar = {"161": Residents(100, 10.0), "061": Residents(1000, 10.0)}

    def of_year(self, year):
        return self.numbers


def _client():
    settings = ServiceSettings(service_name="test", environment="test", log_json=False)
    app, _ = create_app(settings, title="t", description="d")
    app.include_router(api.router)
    app.include_router(api.internal)
    app.state.analytics = FakeRepo()
    app.state.locations = FakeLocations()
    app.state.population = FakePopulation()
    app.state.municipalities = municipalities()
    app.state.response_cache = ResponseCache(60)
    return TestClient(app)


def test_map_lists_all_212_municipalities():
    with _client() as c:
        r = c.get("/api/v1/municipalities")
    assert r.status_code == 200
    data = {m["sifra"]: m for m in r.json()}
    assert len(data) == 212
    assert data["161"]["totals"]["spending"] == 100.0
    assert data["161"]["totals"]["spending_share"] == 0.5
    assert data["001"]["totals"] is None  # no data -> null, still on the map


def test_residents_are_left_out_when_nobody_knows_them():
    with _client() as c:
        known = {m["sifra"]: m["residents"] for m in c.get("/api/v1/municipalities").json()}
        c.app.state.population.numbers = {}
        profile = c.get("/api/v1/municipalities/161?year=2016")
    assert known["161"] == 100 and known["001"] is None
    assert profile.status_code == 200 and profile.json()["residents"] is None


def test_years_are_compared_with_the_median_municipality():
    with _client() as c:
        first, second = c.get("/api/v1/municipalities/161/years").json()
        unknown = c.get("/api/v1/municipalities/999/years")
    assert first["spending_change"] is None and first["typical"]["spending_change"] is None
    assert (second["spending_change"], second["construction_change"]) == (0.5, 3.0)
    # The others changed by 0 and 20%, builders by 0 and 100%.
    assert second["typical"]["spending_change"] == 0.2
    assert second["typical"]["construction_change"] == 1.0
    assert second["spending_per_resident"] == 1.5
    assert second["typical"]["spending_per_resident"] == 0.81  # of the two with residents
    assert unknown.status_code == 404


async def test_construction_is_counted_after_the_start_and_again_after_an_error(monkeypatch):
    monkeypatch.setattr(CountConstruction, "RETRY_SECONDS", 0)
    results, changes = [OSError("database is down"), 5], []

    class Counter:
        async def count_construction(self):
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

    async def changed():
        changes.append(1)

    await CountConstruction(Counter(), changed)()
    results.append(0)
    await CountConstruction(Counter(), changed)()
    assert not results and len(changes) == 1  # nothing to count, nothing changed


def test_cached_answer_is_the_same_and_ignores_the_order_of_parameters():
    url = "/api/v1/municipalities/161/recipients"
    with _client() as c:
        first = c.get(f"{url}?year=2016&limit=5")
        c.app.state.analytics = None  # any further query would fail
        again = c.get(f"{url}?limit=5&year=2016")
    assert again.status_code == 200 and again.json() == first.json()
    assert again.headers["content-type"] == first.headers["content-type"]
    assert again.headers["x-correlation-id"] != first.headers["x-correlation-id"]


def test_profile_sums_months_and_recipient_shares():
    with _client() as c:
        p = c.get("/api/v1/municipalities/161", params={"year": 2016}).json()
        rec = c.get("/api/v1/municipalities/161/recipients").json()
        missing = c.get("/api/v1/municipalities/001")
        unknown = c.get("/api/v1/municipalities/999")
    assert p["naziv"] and p["totals"]["spending"] == 100.0 and p["totals"]["months"] == 2
    assert [m["period"] for m in p["months"]] == ["2016-01", "2016-02"]
    assert rec[0]["share"] == 0.75
    assert missing.status_code == 404 and unknown.status_code == 404


def test_recipients_of_one_month_use_that_months_spending_for_the_share():
    with _client() as c:
        url = "/api/v1/municipalities/161/recipients"
        january = c.get(url, params={"year": 2016, "month": 1}).json()
        no_data = c.get(url, params={"year": 2016, "month": 12}).json()
        invalid = c.get(url, params={"year": 2016, "month": 13})
    assert january[0]["share"] == 0.5  # 30 of January's 60, not of the year's 100
    assert no_data[0]["share"] == 0.0
    assert invalid.status_code == 422


MAP = "/api/v1/municipalities/161/recipient-map"


def test_recipient_map_joins_recipients_at_one_place():
    with _client() as c:
        body = c.get(MAP, params={"year": 2016}).json()
        january = c.get(MAP, params={"year": 2016, "month": 1}).json()
        unknown = c.get("/api/v1/municipalities/999/recipient-map")
    assert body["spending"] == 100.0 and january["spending"] == 60.0
    assert body["located"] == 55.1  # without the private individuals
    first, second = body["places"]
    assert (first["latitude"], first["longitude"], first["amount"]) == (46.05, 14.5, 50.1)
    assert [r["name"] for r in first["recipients"]] == ["A D.O.O.", "B D.D."]
    assert first["source"] == "register" and not first["is_approximate"]
    assert second["source"] == "geoapify" and second["is_approximate"]
    assert "FIZIČNA" not in str(body)
    assert unknown.status_code == 404


def test_only_the_map_fails_without_reference_ingest():
    with _client() as c:
        locations = c.app.state.locations
        locations.error = CircuitOpenError("open")
        down = c.get(MAP)
        others = [c.get("/api/v1/municipalities/161"), c.get(MAP.replace("-map", "s"))]
        locations.error = None
        back = c.get(MAP)
    assert down.status_code == 503 and down.json()["title"] == "Locations Unavailable"
    assert [r.status_code for r in others] == [200, 200]
    assert back.status_code == 200 and locations.calls == 2  # the error was not cached


def test_all_recipients_are_only_available_internally():
    with _client() as c:
        rows = c.get("/internal/v1/municipalities/161/recipients")
        unknown = c.get("/internal/v1/municipalities/999/recipients")
    assert rows.json() == [
        {"name": "A D.O.O.", "address": "X 1"},
        {"name": "A D.O.O.", "address": "X 2"},
    ]
    assert unknown.status_code == 404
    # The gateway makes everything under /api/ public.
    assert not api.internal.prefix.startswith("/api")
