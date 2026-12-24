from decimal import Decimal
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from analytics_api import graphql
from analytics_api.domain import MunicipalityTotals, RecipientSpending, Residents, Totals
from poraba_common.api import create_app
from poraba_common.config import ServiceSettings
from poraba_common.reference import default as municipalities


class Repo:
    def __init__(self):
        self.queries = []

    async def municipalities(self, year):
        self.queries.append("municipalities")
        amounts = (Decimal(v) for v in (200, 100, 50, 30, 20, 40))
        totals = Totals(12, 10, *amounts)
        return [MunicipalityTotals(code, totals) for code in ("001", "002", "003")]

    async def top_recipients(self, obcine, year, limit):
        self.queries.append("top_recipients")
        rows = [RecipientSpending(f"R{i} D.O.O.", "", 1, Decimal(50 - i), 1) for i in range(5)]
        return {o: rows[:limit] for o in obcine}


class Population:
    numbers: ClassVar = {f"{i:03}": Residents(1000 * i, 10.0) for i in range(1, 5)}

    def of_year(self, year):
        return self.numbers


@pytest.fixture
def client():
    settings = ServiceSettings(service_name="test", environment="test", log_json=False)
    app, _ = create_app(settings, title="t", description="d")
    app.include_router(graphql.router)
    app.state.analytics = Repo()
    app.state.population = Population()
    app.state.municipalities = municipalities()
    with TestClient(app) as c:
        yield c


def ask(client, query, **variables):
    r = client.post("/api/graphql", json={"query": query, "variables": variables})
    assert r.status_code == 200
    return r.json()


COMPARE = """
query Compare($sifra: String!) {
  municipality(sifra: $sifra, year: 2025) {
    ...Row
    similar(limit: 3) { ...Row }
  }
}
fragment Row on Municipality {
  sifra naziv residents density
  totals { spending construction }
  recipients(limit: 2) { name amount share }
}
"""


def test_the_number_of_rows_does_not_change_the_number_of_sql_queries(client):
    answer = ask(client, COMPARE, sifra="002")
    assert "errors" not in answer
    own = answer["data"]["municipality"]
    assert own["residents"] == 2000 and own["density"] == 200
    assert own["totals"] == {"spending": 100, "construction": 40}
    assert own["recipients"] == [
        {"name": "R0 D.O.O.", "amount": 50, "share": 0.5},
        {"name": "R1 D.O.O.", "amount": 49, "share": 0.49},
    ]
    assert [m["sifra"] for m in own["similar"]] == ["003", "001", "004"]
    assert own["similar"][2]["totals"] is None  # no data for the year
    # Once for all totals, and for recipients once per level: the municipality, the similar ones.
    assert sorted(client.app.state.analytics.queries) == ["municipalities", *["top_recipients"] * 2]


def test_without_the_population_the_rest_still_answers(client):
    client.app.state.population.numbers = {}
    own = ask(client, COMPARE, sifra="002")["data"]["municipality"]
    assert own["similar"] is None and own["residents"] is None
    assert own["totals"]["spending"] == 100


def test_unknown_municipality_is_null(client):
    assert ask(client, COMPARE, sifra="999")["data"] == {"municipality": None}


def test_large_queries_are_refused(client):
    deep = '{ municipality(sifra: "002", year: 2025) ' + "{ similar " * 8 + "{ sifra }" + " }" * 9
    wide = (
        "{"
        + " ".join(f'a{i}: municipality(sifra: "002", year: 2025) {{ sifra }}' for i in range(30))
        + "}"
    )
    limit = '{ municipality(sifra: "002", year: 2025) { similar(limit: 200) { sifra } } }'
    for query in (deep, wide, limit):
        assert ask(client, query)["errors"]
    assert client.app.state.analytics.queries == []


def test_internal_errors_are_not_shown(client):
    client.app.state.analytics = None
    answer = ask(client, COMPARE, sifra="002")
    assert answer["errors"] and "NoneType" not in str(answer)
