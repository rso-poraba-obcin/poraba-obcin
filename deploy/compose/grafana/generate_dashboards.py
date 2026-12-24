"""Generate the provisioned Grafana dashboards.

Dashboards are code: edit this file and re-run it, instead of clicking in the UI. The same JSON
is written for docker compose and into the Helm chart (Helm can only read files inside the
chart), so never edit either copy by hand.

    python deploy/compose/grafana/generate_dashboards.py
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
OUTS = [
    HERE / "dashboards",
    HERE.parents[1] / "helm" / "poraba" / "files" / "grafana" / "dashboards",
]
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
SVC = 'service=~"$service"'


class Board:
    def __init__(self) -> None:
        self.panels: list[dict] = []
        self.y = 0
        self.x = 0
        self.row_h = 0
        self.next_id = 1

    def row(self, title: str) -> None:
        self._newline()
        self.panels.append(
            {
                "type": "row",
                "title": title,
                "id": self._id(),
                "collapsed": False,
                "gridPos": {"h": 1, "w": 24, "x": 0, "y": self.y},
                "panels": [],
            }
        )
        self.y += 1

    def add(self, panel: dict, w: int, h: int) -> None:
        if self.x + w > 24:
            self._newline()
        panel["id"] = self._id()
        panel["gridPos"] = {"h": h, "w": w, "x": self.x, "y": self.y}
        self.panels.append(panel)
        self.x += w
        self.row_h = max(self.row_h, h)

    def _newline(self) -> None:
        self.y += self.row_h
        self.x, self.row_h = 0, 0

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id - 1


def prom(expr: str, legend: str = "", instant: bool = False) -> dict:
    t = {"datasource": PROM, "expr": expr, "legendFormat": legend or "__auto", "refId": "A"}
    if instant:
        t["instant"], t["range"] = True, False
    return t


def loki(expr: str, legend: str = "") -> dict:
    return {
        "datasource": LOKI,
        "expr": expr,
        "legendFormat": legend,
        "refId": "A",
        "queryType": "range",
    }


def _refs(targets: list[dict]) -> list[dict]:
    for i, t in enumerate(targets):
        t["refId"] = chr(ord("A") + i)
    return targets


def stat(title, targets, unit="short", mappings=None, thresholds=None, desc="", decimals=None):
    defaults = {
        "unit": unit,
        "mappings": mappings or [],
        "thresholds": {
            "mode": "absolute",
            "steps": thresholds or [{"color": "green", "value": None}],
        },
    }
    if decimals is not None:
        defaults["decimals"] = decimals
    return {
        "type": "stat",
        "title": title,
        "description": desc,
        "datasource": targets[0]["datasource"],
        "targets": _refs(targets),
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "colorMode": "background",
            "graphMode": "none",
            "textMode": "auto",
            "justifyMode": "center",
            "orientation": "auto",
        },
    }


def gauge(title, targets, unit="percentunit", desc=""):
    return {
        "type": "gauge",
        "title": title,
        "description": desc,
        "datasource": PROM,
        "targets": _refs(targets),
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "min": 0,
                "max": 1,
                "thresholds": {
                    "mode": "absolute",
                    "steps": [{"color": "blue", "value": None}, {"color": "green", "value": 1}],
                },
            },
            "overrides": [],
        },
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "showThresholdMarkers": False,
        },
    }


def ts(title, targets, unit="short", desc="", stack=False, draw="line"):
    custom = {
        "drawStyle": draw,
        "lineWidth": 1,
        "fillOpacity": 10 if not stack else 60,
        "showPoints": "never",
        "spanNulls": True,
        "stacking": {"mode": "normal" if stack else "none", "group": "A"},
    }
    return {
        "type": "timeseries",
        "title": title,
        "description": desc,
        "datasource": targets[0]["datasource"],
        "targets": _refs(targets),
        "fieldConfig": {"defaults": {"unit": unit, "custom": custom}, "overrides": []},
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def timeline(title, targets, mappings, desc=""):
    return {
        "type": "state-timeline",
        "title": title,
        "description": desc,
        "datasource": PROM,
        "targets": _refs(targets),
        "fieldConfig": {
            "defaults": {
                "mappings": mappings,
                "color": {"mode": "thresholds"},
                "thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}]},
            },
            "overrides": [],
        },
        "options": {
            "showValue": "never",
            "mergeValues": True,
            "rowHeight": 0.8,
            "legend": {"showLegend": False},
        },
    }


def logs(title, expr, desc=""):
    return {
        "type": "logs",
        "title": title,
        "description": desc,
        "datasource": LOKI,
        "targets": [loki(expr)],
        "options": {
            "showTime": True,
            "wrapLogMessage": True,
            "sortOrder": "Descending",
            "enableLogDetails": True,
            "prettifyLogMessage": False,
            "dedupStrategy": "none",
        },
    }


def alert_list(title, desc=""):
    """The alerts of generate_alerts.py that are firing or about to."""
    return {
        "type": "alertlist",
        "title": title,
        "description": desc,
        "options": {
            "viewMode": "list",
            "groupMode": "default",
            "sortOrder": 3,  # newest first
            "maxItems": 20,
            "stateFilter": {
                "firing": True,
                "pending": True,
                "error": True,
                "noData": False,
                "normal": False,
            },
        },
    }


def value_map(pairs):
    return [
        {
            "type": "value",
            "options": {
                str(v): {"text": t, "color": c, "index": i} for i, (v, t, c) in enumerate(pairs)
            },
        }
    ]


UP = value_map([(1, "UP", "green"), (0, "DOWN", "red")])
BREAKER = value_map([(0, "closed", "green"), (1, "half-open", "orange"), (2, "open", "red")])


def custom_var(name, label, values, all_value=".*"):
    opts = [{"text": "All", "value": "$__all", "selected": True}] + [
        {"text": v, "value": v, "selected": False} for v in values
    ]
    return {
        "name": name,
        "label": label,
        "type": "custom",
        "query": ",".join(values),
        "includeAll": True,
        "allValue": all_value,
        "multi": True,
        "current": {"text": ["All"], "value": ["$__all"]},
        "options": opts,
    }


def dashboard(uid, title, description, board, variables=(), refresh="10s", time_from="now-1h"):
    return {
        "uid": uid,
        "title": title,
        "description": description,
        "tags": ["poraba-obcin"],
        "timezone": "browser",
        "schemaVersion": 41,
        "version": 1,
        "editable": True,
        "refresh": refresh,
        "time": {"from": time_from, "to": "now"},
        "templating": {"list": list(variables)},
        "annotations": {"list": []},
        "links": [
            {
                "type": "dashboards",
                "tags": ["poraba-obcin"],
                "asDropdown": False,
                "title": "Poraba občin",
                "includeVars": False,
                "keepTime": True,
            }
        ],
        "panels": board.panels,
    }


# --------------------------------------------------------------------------- services overview


def services() -> dict:
    b = Board()
    b.row("Health")
    b.add(
        stat(
            "Service up",
            [prom('up{job="services", ' + SVC + "}", "{{service}}", True)],
            mappings=UP,
            thresholds=[{"color": "red", "value": None}, {"color": "green", "value": 1}],
            desc="Prometheus can scrape the service's /metrics/.",
        ),
        6,
        4,
    )
    b.add(
        stat(
            "Requests / s",
            [prom("sum(rate(http_requests_total{" + SVC + "}[$__rate_interval]))")],
            unit="reqps",
            decimals=2,
        ),
        4,
        4,
    )
    b.add(
        stat(
            "5xx share (5m)",
            [
                prom(
                    'sum(rate(http_requests_total{status=~"5..", ' + SVC + "}[5m])) / "
                    "clamp_min(sum(rate(http_requests_total{" + SVC + "}[5m])), 1e-9) or vector(0)"
                )
            ],
            unit="percentunit",
            decimals=1,
            thresholds=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 0.01},
                {"color": "red", "value": 0.05},
            ],
        ),
        4,
        4,
    )
    b.add(
        stat(
            "p95 latency (5m)",
            [
                prom(
                    "histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{"
                    + SVC
                    + "}[5m])))"
                )
            ],
            unit="s",
            decimals=3,
            thresholds=[
                {"color": "green", "value": None},
                {"color": "orange", "value": 0.5},
                {"color": "red", "value": 2},
            ],
        ),
        4,
        4,
    )
    b.add(
        stat(
            "UJP circuit breaker",
            [prom('max(circuit_breaker_state{breaker="ujp"})', "", True)],
            mappings=BREAKER,
            desc="Opens after repeated UJP failures; calls then fail fast until a trial call succeeds.",
        ),
        6,
        4,
    )
    b.add(alert_list("Alerts", "Alerts on log patterns. Empty when nothing is wrong."), 24, 7)

    b.row("HTTP")
    b.add(
        ts(
            "Requests / s by route",
            [
                prom(
                    "sum by (service, method, route, status) (rate(http_requests_total{"
                    + SVC
                    + "}[$__rate_interval]))",
                    "{{service}} {{method}} {{route}} {{status}}",
                )
            ],
            unit="reqps",
        ),
        12,
        8,
    )
    b.add(
        ts(
            "Latency p95 by route",
            [
                prom(
                    "histogram_quantile(0.95, sum by (le, service, route) "
                    "(rate(http_request_duration_seconds_bucket{" + SVC + "}[$__rate_interval])))",
                    "{{service}} {{route}}",
                )
            ],
            unit="s",
        ),
        12,
        8,
    )

    b.add(
        ts(
            "Response cache of analytics-api",
            [
                prom(
                    "sum by (result) (rate(response_cache_lookups_total[$__rate_interval]))",
                    "{{result}}",
                )
            ],
            unit="reqps",
            desc="hit: answered from memory. miss: built from the database, e.g. after new data arrived.",
        ),
        24,
        7,
    )

    b.row("Locations of recipients (reference-ingest)")
    b.add(
        ts(
            "Recipients by status",
            [prom("max by (status) (reference_recipients)", "{{status}}")],
            desc="waiting: not in the address register; Geoapify is asked if it has a key.",
        ),
        8,
        7,
    )
    b.add(
        ts(
            "Answers of Geoapify / min",
            [
                prom(
                    "sum by (result) (rate(reference_geoapify_requests_total[$__rate_interval])) * 60",
                    "{{result}}",
                )
            ],
        ),
        8,
        7,
    )
    b.add(
        ts(
            "gRPC calls / s",
            [
                prom(
                    "sum by (service, method, code) (rate(grpc_requests_total[$__rate_interval]))",
                    "{{service}} {{method}} {{code}}",
                )
            ],
            unit="reqps",
        ),
        8,
        7,
    )

    b.row("API gateway (Kubernetes only)")
    b.add(
        ts(
            "Requests / s by service",
            [
                prom(
                    "sum by (exported_service) (rate(label_replace(traefik_service_requests_total, "
                    '"exported_service", "$1", "service", "(.*)@.*")[$__rate_interval:]))',
                    "{{exported_service}}",
                )
            ],
            unit="reqps",
        ),
        12,
        7,
    )
    b.add(
        ts(
            "Requests stopped by the gateway / s",
            [
                prom(
                    'sum by (code) (rate(traefik_entrypoint_requests_total{code=~"401|429|502|504"}'
                    "[$__rate_interval]))",
                    "{{code}}",
                )
            ],
            unit="reqps",
            desc="401: wrong or no password. 429: over the rate limit. 502, 504: the service does not answer.",
        ),
        12,
        7,
    )

    b.row("Events (NATS JetStream)")
    b.add(
        ts(
            "Published / s",
            [
                prom(
                    "sum by (service, event_type) (rate(events_published_total{"
                    + SVC
                    + "}[$__rate_interval]))",
                    "{{service}} → {{event_type}}",
                )
            ],
            unit="ops",
        ),
        8,
        8,
    )
    b.add(
        ts(
            "Consumed / s by outcome",
            [
                prom(
                    "sum by (service, event_type, outcome) (rate(events_consumed_total{"
                    + SVC
                    + "}[$__rate_interval]))",
                    "{{service}} ← {{event_type}} ({{outcome}})",
                )
            ],
            unit="ops",
        ),
        8,
        8,
    )
    b.add(
        ts(
            "Handler duration p95",
            [
                prom(
                    "histogram_quantile(0.95, sum by (le, service, event_type) "
                    "(rate(event_handling_duration_seconds_bucket{"
                    + SVC
                    + "}[$__rate_interval])))",
                    "{{service}} {{event_type}}",
                )
            ],
            unit="s",
        ),
        8,
        8,
    )

    b.row("Logs (Loki)")
    b.add(
        ts(
            "Warnings and errors / min",
            [
                loki(
                    'sum by (service, level) (count_over_time({project="poraba-obcin", '
                    + SVC
                    + '} | json | level=~"warning|error|critical" [1m]))',
                    "{{service}} {{level}}",
                )
            ],
            draw="bars",
            stack=True,
        ),
        24,
        6,
    )
    b.add(
        logs(
            "Service logs",
            '{project="poraba-obcin", ' + SVC + '} | json | level=~"$level"',
            desc="JSON logs of the selected services. Expand a line to see its fields; "
            "click correlation_id to follow one request across services.",
        ),
        24,
        14,
    )

    return dashboard(
        "poraba-services",
        "Services overview",
        "Health, HTTP, events and logs of the Poraba občin microservices.",
        b,
        variables=[
            custom_var(
                "service",
                "Service",
                ["tzijz-ingest", "processing", "analytics-api", "reference-ingest"],
            ),
            custom_var("level", "Log level", ["info", "warning", "error"]),
        ],
    )


# --------------------------------------------------------------------------- ingest / backfill


def ingest() -> dict:
    b = Board()
    b.row("Backfill")
    b.add(
        gauge(
            "Backfill progress",
            [
                prom(
                    'max(tzijz_backfill_months{state="done"}) / max(tzijz_backfill_months{state="total"})'
                )
            ],
            desc="Current or last backfill job: processed municipality-months / total.",
        ),
        6,
        6,
    )
    b.add(stat("Done", [prom('max(tzijz_backfill_months{state="done"})')]), 3, 6)
    b.add(stat("Total", [prom('max(tzijz_backfill_months{state="total"})')]), 3, 6)
    b.add(
        stat(
            "Failed",
            [prom('max(tzijz_backfill_months{state="failed"})')],
            thresholds=[{"color": "green", "value": None}, {"color": "red", "value": 1}],
        ),
        3,
        6,
    )
    b.add(
        stat(
            "ETA",
            [
                prom(
                    '(max(tzijz_backfill_months{state="total"}) - max(tzijz_backfill_months{state="done"}))'
                    ' / (max(deriv(tzijz_backfill_months{state="done"}[10m])) > 0)'
                )
            ],
            unit="s",
            desc="Remaining months / current pace (10 min). Empty when idle.",
        ),
        3,
        6,
    )
    b.add(
        stat(
            "Downloaded (range)",
            [prom("sum(increase(tzijz_downloaded_bytes_total[$__range]))")],
            unit="bytes",
            decimals=1,
        ),
        3,
        6,
    )
    b.add(
        stat(
            "UJP breaker",
            [prom('max(circuit_breaker_state{breaker="ujp"})', "", True)],
            mappings=BREAKER,
        ),
        3,
        6,
    )

    b.row("UJP downloads")
    b.add(
        ts(
            "Fetches / min by result",
            [
                prom(
                    "sum by (status) (rate(tzijz_fetches_total[$__rate_interval])) * 60",
                    "{{status}}",
                )
            ],
            unit="short",
            stack=True,
            draw="bars",
            desc="published = new or changed file, unchanged = same content as before, "
            "not_found = UJP has no file, failed = error (see logs).",
        ),
        12,
        8,
    )
    b.add(
        ts(
            "UJP download duration",
            [
                prom(
                    "histogram_quantile(0.5, sum by (le) (rate(ujp_download_duration_seconds_bucket"
                    "[$__rate_interval])))",
                    "p50",
                ),
                prom(
                    "histogram_quantile(0.95, sum by (le) (rate(ujp_download_duration_seconds_bucket"
                    "[$__rate_interval])))",
                    "p95",
                ),
            ],
            unit="s",
        ),
        12,
        8,
    )
    b.add(
        ts(
            "Download throughput",
            [prom("rate(tzijz_downloaded_bytes_total[$__rate_interval])", "bytes/s")],
            unit="Bps",
        ),
        8,
        7,
    )
    b.add(
        timeline(
            "UJP circuit breaker",
            [prom('max(circuit_breaker_state{breaker="ujp"})', "ujp")],
            mappings=BREAKER,
        ),
        8,
        7,
    )
    b.add(
        ts(
            "Processing lag (events not yet consumed)",
            [
                prom(
                    'sum(events_published_total{event_type="tzijz.month.fetched"}) - '
                    'sum(events_consumed_total{event_type="tzijz.month.fetched"})',
                    "waiting in NATS",
                )
            ],
            desc="Published minus consumed tzijz.month.fetched since the services started "
            "(approximate: resets when a service restarts).",
        ),
        8,
        7,
    )

    b.row("Processing and analytics")
    b.add(
        ts(
            "Payments parsed / s by category",
            [
                prom(
                    "sum by (category) (rate(processing_payments_total[$__rate_interval]))",
                    "{{category}}",
                )
            ],
            unit="ops",
            stack=True,
            desc="spending = net; salary, tax and own are filtered out of the net figures.",
        ),
        8,
        7,
    )
    b.add(
        ts(
            "EUR parsed by category (range)",
            [
                prom(
                    "sum by (category) (increase(processing_payments_eur_total[$__range]))",
                    "{{category}}",
                )
            ],
            unit="currencyEUR",
            draw="bars",
        ),
        8,
        7,
    )
    b.add(
        ts(
            "Month processing p95 / analytics lag",
            [
                prom(
                    "histogram_quantile(0.95, sum by (le) (rate(processing_month_duration_seconds_bucket[$__rate_interval])))",
                    "processing p95 (s)",
                ),
                prom(
                    'sum(events_published_total{event_type="transactions.month.replaced"}) - '
                    'sum(events_consumed_total{event_type="transactions.month.replaced"})',
                    "analytics lag (events)",
                ),
            ],
        ),
        8,
        7,
    )

    b.row("Logs")
    b.add(
        logs(
            "Backfill and failures",
            '{service="tzijz-ingest"} | json | event=~"backfill.*|retry.scheduled|circuit_breaker.*" '
            'or status="failed"',
        ),
        12,
        12,
    )
    b.add(logs("Every fetch", '{service="tzijz-ingest"} | json | event="fetch.finished"'), 12, 12)

    return dashboard(
        "poraba-ingest",
        "Ingest and backfill",
        "UJP TZIJZ downloads, historical backfill progress and processing lag.",
        b,
        refresh="10s",
        time_from="now-3h",
    )


def main() -> None:
    for name, d in {"services.json": services(), "ingest.json": ingest()}.items():
        text = json.dumps(d, indent=2, ensure_ascii=False) + "\n"
        for out in OUTS:
            out.mkdir(parents=True, exist_ok=True)
            (out / name).write_text(text, encoding="utf-8")
            print(out / name)


if __name__ == "__main__":
    main()
