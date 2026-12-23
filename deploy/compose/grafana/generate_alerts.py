"""Generate the provisioned Grafana alert rules (requirement 19: alerts on patterns in the logs).

Alerts are code, like the dashboards: edit this file and re-run it. The same JSON is written for
docker compose and into the Helm chart, so never edit either copy by hand.

    python deploy/compose/grafana/generate_alerts.py

The rules only read Loki. Firing alerts are shown in Grafana under Alerting and in the panel
"Alerts" of the dashboard "Services overview".
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
OUTS = [
    HERE / "provisioning" / "alerting",
    HERE.parents[1] / "helm" / "poraba" / "files" / "grafana" / "alerting",
]
WINDOW_SECONDS = 300
ALL_LOGS = '{project="poraba-obcin"}'
# The monitoring tools are left out: Loki logs every query, so a rule could match itself.
APP_LOGS = '{project="poraba-obcin", service!~"loki|alloy|grafana|prometheus"}'


def count(selector: str, by: str = "") -> str:
    grouping = f" by ({by})" if by else ""
    return f"sum{grouping} (count_over_time({selector} [{WINDOW_SECONDS}s]))"


def rule(
    uid: str,
    title: str,
    expr: str,
    *,
    severity: str,
    summary: str,
    description: str,
    above: float | None = None,
    below: float | None = None,
    pending: str = "0s",
    no_data: str = "OK",
    on_error: str = "KeepLast",
) -> dict:
    """An alert that fires when the log count of the last five minutes crosses a limit."""
    evaluator = (
        {"type": "gt", "params": [above]}
        if above is not None
        else {"type": "lt", "params": [below]}
    )
    time_range = {"from": WINDOW_SECONDS, "to": 0}
    return {
        "uid": uid,
        "title": title,
        "condition": "limit",
        "data": [
            {
                "refId": "count",
                "relativeTimeRange": time_range,
                "datasourceUid": "loki",
                "model": {"refId": "count", "expr": expr, "queryType": "instant"},
            },
            {
                "refId": "limit",
                "relativeTimeRange": time_range,
                "datasourceUid": "__expr__",
                "model": {
                    "refId": "limit",
                    "type": "threshold",
                    "expression": "count",
                    "conditions": [{"evaluator": evaluator}],
                },
            },
        ],
        "for": pending,
        "noDataState": no_data,
        "execErrState": on_error,
        "labels": {"severity": severity},
        "annotations": {"summary": summary, "description": description},
    }


def rules() -> list[dict]:
    return [
        rule(
            "poraba-handler-failed",
            "Event handler failed",
            count(
                APP_LOGS + ' | json | event=~"event.handler_failed|event.rejected|event.invalid"',
                "service",
            ),
            above=0,
            severity="warning",
            summary="{{ $labels.service }} could not process an event",
            description="`event.handler_failed` is retried, at most a minute apart, until it "
            "succeeds, so it needs no action once the cause is gone. `event.rejected` (broken "
            "file) and `event.invalid` are not retried: fix the cause, then send the month again "
            "with POST /api/v1/fetches/resend of tzijz-ingest. The log line has the error.",
        ),
        rule(
            "poraba-breaker-open",
            "Circuit breaker opened",
            count(
                APP_LOGS + ' | json | event="circuit_breaker.state_changed" | state="OPEN"',
                "service, breaker",
            ),
            above=0,
            severity="warning",
            summary="{{ $labels.service }} stopped calling {{ $labels.breaker }}",
            description="The dependency failed several times in a row. Calls fail fast until a "
            "trial call succeeds. The alert ends five minutes after the breaker last opened.",
        ),
        rule(
            "poraba-error-spike",
            "Error spike",
            count(APP_LOGS + ' | json | level=~"error|critical"', "service"),
            above=5,
            severity="critical",
            summary="{{ $labels.service }} logged more than 5 errors in 5 minutes",
            description="Look at the panel with warnings and errors on the dashboard "
            '"Services overview".',
        ),
        rule(
            "poraba-no-logs",
            "No logs collected",
            count(ALL_LOGS),
            below=1,
            pending="2m",
            no_data="Alerting",
            on_error="Alerting",
            severity="critical",
            summary="No logs arrived in the last 5 minutes",
            description="Loki or Alloy is down, so the other log alerts cannot fire either.",
        ),
    ]


def main() -> None:
    config = {
        "apiVersion": 1,
        "groups": [
            {
                "orgId": 1,
                "name": "logs",
                "folder": "Poraba občin",
                "interval": "30s",
                "rules": rules(),
            }
        ],
    }
    text = json.dumps(config, indent=2, ensure_ascii=False) + "\n"
    for out in OUTS:
        out.mkdir(parents=True, exist_ok=True)
        path = out / "log-alerts.json"
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path)


if __name__ == "__main__":
    main()
