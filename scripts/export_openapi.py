"""Write the OpenAPI document of every Python service to docs/api/<service>.json.

    uv run python scripts/export_openapi.py            # after changing an endpoint
    uv run python scripts/export_openapi.py --check    # in CI: fails if a file is out of date

Both fail if an endpoint, field, parameter or error has no description or example.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "api"
SERVICES = {
    "tzijz-ingest": "tzijz_ingest",
    "processing": "processing",
    "analytics-api": "analytics_api",
    "reference-ingest": "reference_ingest",
}
# Required settings; nothing connects to them, because the apps are only imported.
PLACEHOLDERS = {
    "DATABASE_URL": "postgresql+asyncpg://unused@unused/unused",
    "BLOB_CONNECTION_STRING": "unused",
}


def main() -> None:
    is_check = "--check" in sys.argv[1:]
    os.environ.update(PLACEHOLDERS)
    from poraba_common.openapi import gaps

    problems = []
    for service, package in SERVICES.items():
        spec = importlib.import_module(f"{package}.main").app.openapi()
        problems += [f"{service}: {gap}" for gap in gaps(spec)]
        text = json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
        path = OUT / f"{service}.json"
        if is_check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                problems.append(f"{path.name} is out of date: run scripts/export_openapi.py")
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"docs/api/{path.name}: {len(spec['paths'])} paths")
    if problems:
        sys.exit("\n".join(problems))
    if is_check:
        print("API documentation is complete and up to date")


if __name__ == "__main__":
    main()
