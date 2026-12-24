"""Prometheus metrics (requirement 20).

Every service exposes GET /metrics. Common series:
- http_requests_total{service, method, route, status}
- http_request_duration_seconds{service, method, route}       (histogram -> latency percentiles)
- grpc_requests_total{service, method, code}
- grpc_request_duration_seconds{service, method}
- events_published_total{service, event_type}
- events_consumed_total{service, event_type, outcome}
- event_handling_duration_seconds{service, event_type}
- circuit_breaker_state{service, breaker}                      (0 closed, 1 half-open, 2 open)
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests handled", ["service", "method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["service", "method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
GRPC_REQUESTS = Counter("grpc_requests_total", "gRPC calls handled", ["service", "method", "code"])
GRPC_LATENCY = Histogram(
    "grpc_request_duration_seconds",
    "gRPC call latency",
    ["service", "method"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
)
EVENTS_PUBLISHED = Counter("events_published_total", "Events published", ["service", "event_type"])
EVENTS_CONSUMED = Counter(
    "events_consumed_total", "Events consumed", ["service", "event_type", "outcome"]
)
EVENT_LATENCY = Histogram(
    "event_handling_duration_seconds", "Event handler duration", ["service", "event_type"]
)
BREAKER_STATE = Gauge(
    "circuit_breaker_state",
    "Circuit breaker state (0 closed, 1 half-open, 2 open)",
    ["service", "breaker"],
)
