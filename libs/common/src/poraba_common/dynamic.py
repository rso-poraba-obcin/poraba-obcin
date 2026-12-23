"""Settings that change while a service runs (requirement 14).

The configuration server is a NATS JetStream key-value bucket. Keys are `<service>.<setting>`
or `all.<setting>`; a key for one service wins over `all`. Only settings declared with
`dynamic=True` are read from it, and for those the bucket wins over every startup source.

- A value that does not fit the setting's type is rejected and the current value stays.
- Deleting a key brings the startup value back.
- While NATS is down, services keep their last values.

Changes are pushed by a watch. The whole bucket is also read again every `resync_seconds`,
because a watch can end without an error when NATS restarts.

`poraba-config` changes values from inside a service container:

    poraba-config list
    poraba-config set log_level DEBUG          # this service
    poraba-config set log_level DEBUG --all    # every service
    poraba-config unset log_level
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib
import logging
import os
import sys
import time
from collections.abc import Callable
from typing import Annotated, Any

import nats
import yaml
from nats.js import JetStreamContext
from nats.js.api import KeyValueConfig, StorageType
from nats.js.errors import BucketNotFoundError, NoKeysError, NotFoundError
from nats.js.kv import KV_DEL, KV_PURGE, KeyValue
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from poraba_common.config import ServiceSettings, field_flag
from poraba_common.logs import get_logger

BUCKET = "config"
ALL_SERVICES = "all"

log = get_logger(__name__)


class SettingOut(BaseModel):
    name: str = Field(description="Name of the setting", examples=["log_level"])
    value: Any = Field(description="Value in use; secrets are masked", examples=["INFO"])
    source: str = Field(
        description="`default`, `file`, `.env`, `environment`, or the key on the config server",
        examples=["environment"],
    )
    dynamic: bool = Field(description="Can change without a restart", examples=[True])
    description: str = Field(description="What the setting does", examples=["Minimum log level."])


def dynamic_fields(settings_cls: type[BaseModel]) -> dict[str, FieldInfo]:
    return {n: i for n, i in settings_cls.model_fields.items() if field_flag(i, "dynamic")}


def parse(info: FieldInfo, raw: str) -> Any:
    """Turn the stored text into the setting's type; raises ValidationError."""
    return TypeAdapter(Annotated[info.annotation, info]).validate_strings(raw)


async def open_bucket(js: JetStreamContext) -> KeyValue:
    try:
        return await js.key_value(BUCKET)
    except (BucketNotFoundError, NotFoundError):
        return await js.create_key_value(
            KeyValueConfig(bucket=BUCKET, history=10, storage=StorageType.FILE)
        )


class DynamicConfig:
    """Keeps the dynamic fields of `settings` equal to the bucket."""

    def __init__(
        self, settings: ServiceSettings, *, resync_seconds: float = 60, retry_seconds: float = 5
    ) -> None:
        self.settings = settings
        self.resync_seconds = resync_seconds
        self.retry_seconds = retry_seconds
        self._fields = dynamic_fields(type(settings))
        self._startup = {name: getattr(settings, name) for name in self._fields}
        self._startup_sources = _startup_sources(settings)
        self._keys: dict[str, str] = {}  # setting -> key its value comes from
        self._rejected: dict[str, str] = {}  # key -> invalid text already reported
        self._callbacks: dict[str, Callable[[Any], None]] = {}
        self._synced = asyncio.Event()
        self._task: asyncio.Task | None = None

    def on_change(self, name: str, callback: Callable[[Any], None]) -> None:
        """Call `callback(new_value)` when the setting changes."""
        if name not in self._fields:
            raise ValueError(f"{name} is not a dynamic setting")
        self._callbacks[name] = callback

    def apply(self, values: dict[str, str]) -> None:
        """Bring the settings in line with the full content of the bucket."""
        for name, info in self._fields.items():
            keys = (f"{self.settings.service_name}.{name}", f"{ALL_SERVICES}.{name}")
            key = next((k for k in keys if k in values), None)
            if key is None:
                self._keys.pop(name, None)
                self._set(name, self._startup[name], "startup")
                continue
            try:
                value = parse(info, values[key])
            except ValidationError as exc:
                if self._rejected.get(key) != values[key]:
                    self._rejected[key] = values[key]
                    log.warning(
                        "config.rejected",
                        key=key,
                        value=values[key],
                        reason=exc.errors()[0]["msg"],
                        kept=getattr(self.settings, name),
                    )
                continue
            self._rejected.pop(key, None)
            self._keys[name] = key
            self._set(name, value, key)

    def _set(self, name: str, value: Any, source: str) -> None:
        old = getattr(self.settings, name)
        if value == old:
            return
        setattr(self.settings, name, value)
        change = {"setting": name, "old": old, "new": value, "source": source}
        # The log level itself may change here: report it while warnings are let through.
        is_visible = logging.getLogger().isEnabledFor(logging.WARNING)
        if is_visible:
            log.warning("config.changed", **change)
        if callback := self._callbacks.get(name):
            callback(value)
        if not is_visible:
            log.warning("config.changed", **change)

    def describe(self) -> list[SettingOut]:
        masked = self.settings.safe_dump()
        return [
            SettingOut(
                name=name,
                value=masked[name],
                source=self._keys.get(name, self._startup_sources[name]),
                dynamic=name in self._fields,
                description=info.description or "",
            )
            for name, info in type(self.settings).model_fields.items()
        ]

    async def start(self, js: JetStreamContext, timeout_seconds: float = 5) -> None:
        """Load the bucket, then follow it. The service also starts if this fails."""
        self._task = asyncio.create_task(self._follow(js), name="dynamic-config")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._synced.wait(), timeout_seconds)

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _follow(self, js: JetStreamContext) -> None:
        is_failing = False
        while True:
            try:
                await self._watch_once(js)
                if is_failing:
                    is_failing = False
                    log.info("config.sync_restored")
            except Exception as exc:
                if not is_failing:
                    is_failing = True
                    log.warning("config.sync_failed", error=f"{type(exc).__name__}: {exc}")
                await asyncio.sleep(self.retry_seconds)

    async def _watch_once(self, js: JetStreamContext) -> None:
        """Read the whole bucket, then apply changes until it is time to read it again."""
        watcher = await (await open_bucket(js)).watch(">")
        try:
            values: dict[str, str] = {}
            while (entry := await watcher.updates(timeout=5)) is not None:
                _update(values, entry)
            self.apply(values)
            self._synced.set()

            end = time.monotonic() + self.resync_seconds
            while (left := end - time.monotonic()) > 0:
                try:
                    entry = await watcher.updates(timeout=left)
                except nats.errors.TimeoutError:
                    return
                if entry is not None:
                    _update(values, entry)
                    self.apply(values)
        finally:
            with contextlib.suppress(Exception):
                await watcher.stop()


def _update(values: dict[str, str], entry: KeyValue.Entry) -> None:
    if entry.operation in (KV_DEL, KV_PURGE):
        values.pop(entry.key, None)
    else:
        values[entry.key] = (entry.value or b"").decode(errors="replace")


def _startup_sources(settings: ServiceSettings) -> dict[str, str]:
    """Where each value came from at startup, in the order of precedence of ServiceSettings."""
    env = {name.lower() for name in os.environ}
    in_file: set[str] = set()
    path = os.environ.get("CONFIG_FILE")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            in_file = set(yaml.safe_load(f) or {})
    out = {}
    for name in type(settings).model_fields:
        if name in env:
            out[name] = "environment"
        elif name not in settings.model_fields_set:
            out[name] = "default"
        else:
            out[name] = "file" if name in in_file else ".env"
    return out


# --------------------------------------------------------------------------- command line


async def _ignore(_exc: Exception) -> None:
    pass


async def _command(args: argparse.Namespace) -> None:
    settings: Any = importlib.import_module(f"{os.environ['SERVICE_PACKAGE']}.config").Settings()
    fields = dynamic_fields(type(settings))
    if args.command != "list":
        if args.name not in fields:
            sys.exit(f"{args.name} is not a dynamic setting; choose from: {', '.join(fields)}")
        key = f"{ALL_SERVICES if args.all else settings.service_name}.{args.name}"

    try:
        nc = await nats.connect(
            settings.nats_url,
            connect_timeout=settings.nats_connect_timeout_seconds,
            allow_reconnect=False,
            max_reconnect_attempts=1,
            error_cb=_ignore,  # the default prints a traceback for every attempt
        )
    except Exception as exc:
        sys.exit(f"cannot reach the config server at {settings.nats_url}: {exc}")
    try:
        bucket = await open_bucket(nc.jetstream())
        if args.command == "set":
            try:
                parse(fields[args.name], args.value)
            except ValidationError as exc:
                sys.exit(f"{args.value!r} is not valid for {args.name}: {exc.errors()[0]['msg']}")
            await bucket.put(key, args.value.encode())
            print(f"{key} = {args.value}")
        elif args.command == "unset":
            await bucket.delete(key)
            print(f"{key} removed")
        else:
            try:
                keys = await bucket.keys()
            except NoKeysError:
                keys = []
            for key in sorted(keys):
                print(f"{key} = {((await bucket.get(key)).value or b'').decode()}")
            if not keys:
                print("no values set: every service uses its startup configuration")
    finally:
        await nc.close()


def cli() -> None:
    """`poraba-config`: read and change dynamic settings, run inside a service container."""
    parser = argparse.ArgumentParser(prog="poraba-config", description="Change settings at runtime")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="values on the config server")
    for name, text in (("set", "change a setting"), ("unset", "go back to the startup value")):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("name", help="setting, e.g. log_level")
        if name == "set":
            sub.add_argument("value")
        sub.add_argument("--all", action="store_true", help="every service, not only this one")
    asyncio.run(_command(parser.parse_args()))


if __name__ == "__main__":
    cli()
