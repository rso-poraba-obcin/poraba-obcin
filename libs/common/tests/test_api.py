from fastapi import APIRouter
from fastapi.testclient import TestClient

from poraba_common.api import AppError, create_app, problem_responses
from poraba_common.config import ServiceSettings
from poraba_common.config_docs import render


def _app():
    settings = ServiceSettings(service_name="test", environment="test", log_json=False)
    app, health = create_app(settings, title="t", description="d")
    router = APIRouter(prefix="/api/v1")

    @router.get(
        "/items/{item_id}", responses=problem_responses((404, "Not Found", "item 7 does not exist"))
    )
    async def get_item(item_id: int):
        raise AppError(404, "Not Found", f"item {item_id} does not exist")

    app.include_router(router)
    return app, health


def test_problem_json_and_correlation_header():
    app, _ = _app()
    with TestClient(app) as c:
        r = c.get("/api/v1/items/7", headers={"X-Correlation-ID": "abc"})
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/problem+json"
    assert r.json()["detail"] == "item 7 does not exist"
    assert r.json()["correlation_id"] == "abc"
    assert r.headers["X-Correlation-ID"] == "abc"


def test_validation_error_is_problem_json():
    app, _ = _app()
    with TestClient(app) as c:
        r = c.get("/api/v1/items/not-a-number")
    assert r.status_code == 422
    assert r.json()["errors"][0]["loc"] == ["path", "item_id"]


def test_readiness_reports_failed_dependency():
    app, health = _app()

    async def ok():
        return None

    async def broken():
        raise RuntimeError("db unreachable")

    health.register("nats", ok)
    health.register("database", broken)
    with TestClient(app) as c:
        assert c.get("/health/live").status_code == 200
        r = c.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["database"]["error"] == "db unreachable"
    assert r.json()["checks"]["nats"]["status"] == "up"


def test_service_stays_ready_without_an_optional_dependency():
    app, health = _app()

    async def ok():
        return None

    async def broken():
        raise RuntimeError("not connected to NATS")

    health.register("database", ok)
    health.register("nats", broken, critical=False)
    with TestClient(app) as c:
        r = c.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["status"] == "degraded"
    assert r.json()["checks"]["nats"]["status"] == "down"


def test_docs_use_the_public_prefix_of_the_gateway_only_when_there_is_one():
    app, _ = _app()
    behind_gateway = {"X-Forwarded-Prefix": "/admin/test"}
    with TestClient(app) as c:
        assert "'/admin/test/openapi.json'" in c.get("/docs", headers=behind_gateway).text
        spec = c.get("/openapi.json", headers=behind_gateway).json()
        assert {"url": "/admin/test"} in spec["servers"]
        assert c.get("/health/live", headers=behind_gateway).status_code == 200
        assert "'/openapi.json'" in c.get("/docs").text
        assert "servers" not in c.get("/openapi.json").json()


def test_metrics_record_route_template():
    app, _ = _app()
    with TestClient(app) as c:
        c.get("/api/v1/items/1")
        body = c.get("/metrics/").text
    assert 'route="/api/v1/items/{item_id}"' in body


def test_config_docs_lists_every_field():
    md = render(ServiceSettings, "common")
    assert "`SERVICE_NAME` | *(required)*" in md
    assert "`LOG_LEVEL` | `INFO` | yes |" in md
