"""reference-ingest specific Prometheus series (requirement 20).

- reference_recipients{status}               collected recipients by status
- reference_geoapify_requests_total{result}  answers of Geoapify: located, not_found, failed
- geoapify_request_duration_seconds          one Geoapify request (successful attempts)
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

RECIPIENTS = Gauge("reference_recipients", "Collected recipients by status", ["status"])
GEOAPIFY_REQUESTS = Counter(
    "reference_geoapify_requests_total", "Places Geoapify was asked about", ["result"]
)
GEOAPIFY_LATENCY = Histogram(
    "geoapify_request_duration_seconds",
    "Duration of one Geoapify request",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
)
