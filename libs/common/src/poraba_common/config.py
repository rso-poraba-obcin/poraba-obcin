"""Layered service configuration (requirement 14).

Sources, highest priority first:
  1. explicit kwargs (tests)
  2. environment variables (Kubernetes env / Secrets, docker-compose)
  3. `.env` file in the working directory (local dev only)
  4. YAML file at $CONFIG_FILE (Kubernetes ConfigMap mounted as a file)
  5. defaults declared on the settings class

Fields marked `dynamic=True` can also change while the service runs: for those the
config server (a NATS key-value bucket, see `poraba_common.dynamic`) wins over all of
the above. Everything else is read once at startup.

Every field must have a `description`. `poraba-config-docs` turns them into the
parameter table in docs/configuration.md.
"""

from __future__ import annotations

import os
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)


def setting(
    default: Any = ..., *, description: str, dynamic: bool = False, secret: bool = False, **kw: Any
) -> Any:
    """Declare a config parameter. `dynamic` = may change at runtime; `secret` = never log/print."""
    extra = {"dynamic": dynamic, "secret": secret}
    return Field(default, description=description, json_schema_extra=extra, **kw)


def field_flag(info: FieldInfo, name: str) -> bool:
    extra = info.json_schema_extra
    return bool(isinstance(extra, dict) and extra.get(name))


class ServiceSettings(BaseSettings):
    """Settings shared by every Python microservice. Services subclass this."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=False,
    )

    service_name: str = setting(
        description="Logical service name used in logs, metrics and events."
    )
    environment: Literal["local", "dev", "prod", "test"] = setting(
        "local", description="Deployment environment."
    )
    http_host: str = setting("0.0.0.0", description="Interface the HTTP server binds to.")
    http_port: int = setting(8000, description="Port of the HTTP server (REST, /health, /metrics).")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = setting(
        "INFO", description="Minimum log level.", dynamic=True
    )
    log_json: bool = setting(
        True, description="Emit JSON logs (true in containers, false for local console)."
    )
    readiness_timeout_seconds: float = setting(
        2.0, description="Timeout for each dependency check in /health/ready."
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        sources: list[PydanticBaseSettingsSource] = [init_settings, env_settings, dotenv_settings]
        config_file = os.environ.get("CONFIG_FILE")
        if config_file and os.path.exists(config_file):
            sources.append(YamlConfigSettingsSource(settings_cls, yaml_file=config_file))
        sources.append(file_secret_settings)
        return tuple(sources)

    def safe_dump(self) -> dict[str, Any]:
        """Settings with secrets masked, for logging at startup."""
        out: dict[str, Any] = {}
        for name, info in type(self).model_fields.items():
            out[name] = "***" if field_flag(info, "secret") else getattr(self, name)
        return out


class DatabaseSettings(BaseModel):
    database_url: str = setting(
        description="SQLAlchemy async URL of this service's own database (postgresql+asyncpg://...).",
        secret=True,
    )
    database_pool_size: int = setting(5, description="Connection pool size.")


class NatsSettings(BaseModel):
    nats_url: str = setting("nats://nats:4222", description="NATS server URL.")
    nats_connect_timeout_seconds: float = setting(
        5.0, description="Timeout for connecting to NATS."
    )


class BlobSettings(BaseModel):
    blob_connection_string: str = setting(
        description="Azure Blob Storage connection string (Azurite locally).", secret=True
    )
    blob_container: str = setting("tzijz-raw", description="Container holding raw UJP XLSX files.")
