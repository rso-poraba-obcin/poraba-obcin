"""Completes the OpenAPI document that FastAPI generates (requirement 5).

- Every successful response gets an example payload, built from the examples of its fields.
- Errors are documented as they are sent: `application/problem+json` with one example per cause.
  FastAPI would describe validation errors (422) in its own format, which we do not use.

`gaps()` lists what is still undocumented; scripts/export_openapi.py fails if there is anything.
"""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import FastAPI

JSON = "application/json"
PROBLEM_JSON = "application/problem+json"
_PROBLEM_REF = "#/components/schemas/Problem"
_CORRELATION_ID = "e554b4bb029049a5a765453fdfec969b"
_VALIDATION = {
    "type": "about:blank",
    "title": "Validation Error",
    "status": 422,
    "detail": "Request is invalid",
    "correlation_id": _CORRELATION_ID,
    "errors": [
        {
            "loc": ["query", "limit"],
            "msg": "Input should be a valid integer, unable to parse string as an integer",
            "type": "int_parsing",
        }
    ],
}


def problem_example(status: int, title: str, detail: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "about:blank", "title": title, "status": status}
    if detail is not None:
        out["detail"] = detail
    return {**out, "correlation_id": _CORRELATION_ID}


def install(app: FastAPI) -> None:
    """Make `app.openapi()`, and with it /docs and /openapi.json, return the completed document."""
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = complete(generate())
        return app.openapi_schema

    app.openapi = openapi


def complete(spec: dict[str, Any]) -> dict[str, Any]:
    schemas = spec["components"]["schemas"]
    for path, _method, operation in _operations(spec):
        body = operation.get("requestBody", {}).get("content", {}).get(JSON)
        if body is not None:
            _add_example(body, schemas)
        for code, response in operation["responses"].items():
            content = response.get("content", {})
            plain = content.get(JSON)
            if plain is None:
                continue
            ref = plain["schema"].get("$ref", "")
            if ref == _PROBLEM_REF or ref.endswith("/HTTPValidationError"):
                examples = dict(content.get(PROBLEM_JSON, {}).get("examples", {}))
                if code == "422":
                    response["description"] = "The request is invalid"
                    examples["Validation Error"] = {"value": _VALIDATION}
                url = _example_url(path, operation)
                for name, example in examples.items():
                    examples[name] = {"value": {**example["value"], "instance": url}}
                response["content"] = {
                    PROBLEM_JSON: {"schema": {"$ref": _PROBLEM_REF}, "examples": examples}
                }
            else:
                _add_example(plain, schemas)
    for unused in ("HTTPValidationError", "ValidationError"):
        schemas.pop(unused, None)
    return spec


def example_of(schema: dict[str, Any], schemas: dict[str, Any]) -> Any:
    """Build an example payload; raises LookupError naming the first field without one."""
    if schema.get("examples"):
        return schema["examples"][0]
    if "$ref" in schema:
        return example_of(schemas[schema["$ref"].rsplit("/", 1)[-1]], schemas)
    if "const" in schema:
        return schema["const"]
    for option in schema.get("anyOf", []):
        if "$ref" in option:
            return example_of(option, schemas)
    if "properties" in schema:
        out = {}
        for name, field in schema["properties"].items():
            try:
                out[name] = example_of(field, schemas)
            except LookupError as exc:
                raise LookupError(f"{schema.get('title', '?')}.{name}") from exc
        return out
    if schema.get("type") == "array":
        return [example_of(schema["items"], schemas)]
    raise LookupError(schema.get("title", "?"))


def gaps(spec: dict[str, Any]) -> list[str]:
    """What a reader of the documentation would miss."""
    out = []
    schemas = spec["components"]["schemas"]
    for name, schema in schemas.items():
        for field, info in schema.get("properties", {}).items():
            if not info.get("description"):
                out.append(f"{name}.{field}: no description")
    for path, method, operation in _operations(spec):
        where = f"{method.upper()} {path}"
        if not operation.get("summary"):
            out.append(f"{where}: no summary")
        for parameter in operation.get("parameters", []):
            if not parameter.get("description"):
                out.append(f"{where}: parameter {parameter['name']} has no description")
        for code, response in operation["responses"].items():
            for media in response.get("content", {}).values():
                if "example" in media or media.get("examples"):
                    continue
                try:
                    example_of(media["schema"], schemas)
                except LookupError as exc:
                    out.append(f"{where}: response {code} has no example ({exc})")
                else:
                    out.append(f"{where}: response {code} has no example")
    return out


def _operations(spec: dict[str, Any]):
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            yield path, method, operation


def _add_example(media: dict[str, Any], schemas: dict[str, Any]) -> None:
    if "example" in media or "examples" in media:
        return
    with contextlib.suppress(LookupError):  # reported by gaps()
        media["example"] = example_of(media["schema"], schemas)


def _example_url(path: str, operation: dict[str, Any]) -> str:
    for parameter in operation.get("parameters", []):
        examples = parameter.get("schema", {}).get("examples") or parameter.get("examples")
        if parameter["in"] == "path" and examples:
            path = path.replace(f"{{{parameter['name']}}}", str(examples[0]))
    return path
