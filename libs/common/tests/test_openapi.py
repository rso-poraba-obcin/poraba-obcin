from fastapi import APIRouter
from pydantic import BaseModel, Field

from poraba_common.api import create_app, problem_responses
from poraba_common.config import ServiceSettings
from poraba_common.openapi import PROBLEM_JSON, gaps


class Item(BaseModel):
    id: int = Field(description="Number", examples=[7])
    note: str | None = Field(None, description="Note", examples=[None])


class Undocumented(BaseModel):
    id: int


def _spec(router: APIRouter) -> dict:
    settings = ServiceSettings(service_name="test", environment="test", log_json=False)
    app, _ = create_app(settings, title="t", description="d")
    app.include_router(router)
    return app.openapi()


def test_documents_payloads_and_errors_as_they_are_sent():
    router = APIRouter()

    @router.get(
        "/items",
        summary="Items",
        response_model=list[Item],
        responses=problem_responses((404, "Not Found", "no items"), (404, "No Data", "empty")),
    )
    async def items(limit: int = 1): ...

    spec = _spec(router)
    responses = spec["paths"]["/items"]["get"]["responses"]
    ok = responses["200"]["content"]["application/json"]
    assert ok["example"] == [{"id": 7, "note": None}]

    not_found = responses["404"]["content"]
    assert list(not_found) == [PROBLEM_JSON]
    assert list(not_found[PROBLEM_JSON]["examples"]) == ["Not Found", "No Data"]
    assert not_found[PROBLEM_JSON]["examples"]["No Data"]["value"]["instance"] == "/items"

    invalid = responses["422"]["content"]
    assert list(invalid) == [PROBLEM_JSON]
    assert invalid[PROBLEM_JSON]["schema"] == {"$ref": "#/components/schemas/Problem"}
    assert "HTTPValidationError" not in spec["components"]["schemas"]


def test_gaps_names_what_is_missing():
    router = APIRouter()

    @router.get("/bare", response_model=Undocumented)
    async def bare(limit: int = 1): ...

    found = gaps(_spec(router))
    assert "Undocumented.id: no description" in found
    assert "GET /bare: parameter limit has no description" in found
    assert any(f.startswith("GET /bare: response 200 has no example") for f in found)
