import asyncio
import logging

import httpx
import pytest

from poraba_common.api import create_app
from poraba_common.config import ServiceSettings, setting
from poraba_common.dynamic import DynamicConfig


class Settings(ServiceSettings):
    service_name: str = setting("svc", description="Name.")
    pause_seconds: float = setting(1.0, ge=0, dynamic=True, description="Pause.")
    is_enabled: bool = setting(True, dynamic=True, description="Switch.")
    fixed: int = setting(5, description="Read once at startup.")
    password: str = setting("hunter2", secret=True, description="Secret.")


@pytest.fixture
def config(monkeypatch):
    for name in ("SERVICE_NAME", "LOG_LEVEL", "CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)
    return DynamicConfig(Settings(_env_file=None))


def test_values_are_converted_to_the_type_of_the_setting(config):
    config.apply({"svc.pause_seconds": "0.5", "svc.is_enabled": "false"})
    assert config.settings.pause_seconds == 0.5
    assert config.settings.is_enabled is False


def test_key_of_the_service_wins_over_all(config):
    config.apply({"all.log_level": "WARNING"})
    assert config.settings.log_level == "WARNING"
    config.apply({"all.log_level": "WARNING", "svc.log_level": "DEBUG"})
    assert config.settings.log_level == "DEBUG"
    config.apply({"all.log_level": "WARNING"})
    assert config.settings.log_level == "WARNING"


@pytest.mark.parametrize(
    ("name", "bad"),
    [("log_level", "BANANA"), ("pause_seconds", "-1"), ("pause_seconds", "x"), ("is_enabled", "")],
)
def test_invalid_value_keeps_the_current_one(config, name, bad):
    config.apply({"svc.log_level": "ERROR", "svc.pause_seconds": "3", "svc.is_enabled": "off"})
    before = getattr(config.settings, name)
    config.apply({f"svc.{name}": bad})
    assert getattr(config.settings, name) == before


def test_removed_key_brings_the_startup_value_back(config):
    config.apply({"svc.pause_seconds": "9"})
    config.apply({})
    assert config.settings.pause_seconds == 1.0


def test_only_dynamic_settings_of_this_service_change(config):
    config.apply({"svc.fixed": "6", "svc.password": "x", "other.pause_seconds": "7"})
    assert (config.settings.fixed, config.settings.password) == (5, "hunter2")
    assert config.settings.pause_seconds == 1.0
    with pytest.raises(ValueError, match="not a dynamic setting"):
        config.on_change("fixed", print)


def test_callback_runs_only_when_the_value_changes(config):
    seen = []
    config.on_change("pause_seconds", seen.append)
    for raw in ("1.0", "2", "2.0", "bad"):
        config.apply({"svc.pause_seconds": raw})
    assert seen == [2.0]


async def test_service_starts_without_the_config_server(config):
    class Down:
        async def key_value(self, _bucket):
            raise ConnectionError("nats down")

    await config.start(Down(), timeout_seconds=0.05)
    try:
        assert config.settings.pause_seconds == 1.0
        assert not config._task.done()  # keeps trying
    finally:
        await config.close()
    await asyncio.sleep(0)
    assert config._task.done()


async def test_config_endpoint_shows_sources_and_masks_secrets(monkeypatch, tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text("fixed: 7\n", encoding="utf-8")
    monkeypatch.setenv("CONFIG_FILE", str(file))
    monkeypatch.setenv("PAUSE_SECONDS", "2")
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    app, _ = create_app(Settings(_env_file=None), title="t", description="d")
    root = logging.getLogger()
    level = root.level
    try:
        app.state.config.apply({"all.log_level": "ERROR"})
        assert root.level == logging.ERROR  # the log level really changes
    finally:
        root.setLevel(level)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        response = await client.get("/config")
    out = {s["name"]: s for s in response.json()}
    assert out["log_level"]["source"] == "all.log_level"
    assert (out["pause_seconds"]["value"], out["pause_seconds"]["source"]) == (2.0, "environment")
    assert (out["fixed"]["value"], out["fixed"]["source"]) == (7, "file")
    assert out["is_enabled"]["source"] == "default"
    assert out["password"]["value"] == "***"
    assert "hunter2" not in response.text
