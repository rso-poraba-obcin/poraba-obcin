"""processing specific Prometheus series (the `service` label comes from the scrape target).

- processing_payments_total{category}        payments parsed, by category
- processing_payments_eur_total{category}    their amount in EUR
- processing_month_duration_seconds          parse + store + publish of one municipality-month
"""

from __future__ import annotations

from prometheus_client import Counter, Histogram

PAYMENTS = Counter("processing_payments_total", "Payments parsed, by category", ["category"])
PAYMENTS_EUR = Counter("processing_payments_eur_total", "EUR of parsed payments", ["category"])
MONTH_DURATION = Histogram(
    "processing_month_duration_seconds",
    "Parse + store + publish one municipality-month",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 15),
)
