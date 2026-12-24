"""Structured JSON logging (requirement 19).

All logs (ours, uvicorn, sqlalchemy, nats) go through structlog and are written to
stdout as one JSON object per line. The collector (Grafana Alloy locally) ships
them to Loki. Request/event context (correlation_id, tenant_id) is attached
automatically via contextvars.
"""

from __future__ import annotations

import logging
import sys

import structlog

_configured = False


def configure_logging(service_name: str, level: str = "INFO", json: bool = True) -> None:
    global _configured

    shared: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        _add_service(service_name),
    ]
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            renderer,
        ],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
    # Access logs are replaced by our own request log line (with route + duration).
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # The Azure SDK logs every blob request with all headers at INFO: pure noise.
    logging.getLogger("azure.core.pipeline.policies.http_logging_policy").setLevel(logging.WARNING)
    # httpx logs every request with its full URL at INFO, which would include API keys.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _configured = True


def set_level(level: str) -> None:
    """Change the log level at runtime (dynamic config)."""
    logging.getLogger().setLevel(level)


def _add_service(service_name: str) -> structlog.types.Processor:
    def processor(_logger, _method, event_dict):
        event_dict.setdefault("service", service_name)
        return event_dict

    return processor


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
