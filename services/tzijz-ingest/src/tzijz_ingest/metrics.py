"""tzijz-ingest specific Prometheus series (requirement 20).

The `service` label is added by Prometheus from the scrape target, so these series
don't carry it themselves.

- tzijz_fetches_total{status}            finished fetches by final status
- tzijz_downloaded_bytes_total           bytes downloaded from UJP
- ujp_download_duration_seconds          one UJP download (successful attempts)
- tzijz_backfill_months{state}           progress of the current backfill job
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

FETCHES = Counter("tzijz_fetches_total", "Finished fetches by final status", ["status"])
DOWNLOADED_BYTES = Counter("tzijz_downloaded_bytes_total", "Bytes downloaded from UJP")
UJP_LATENCY = Histogram(
    "ujp_download_duration_seconds",
    "Duration of one UJP download",
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 15, 30, 60),
)
BACKFILL = Gauge(
    "tzijz_backfill_months",
    "Months in the current backfill job: total, done (incl. skipped), failed",
    ["state"],
)
