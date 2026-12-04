"""Prometheus text for the loopback operator endpoint."""

import time

from provider_registry import PROVIDERS, REQUEST_OUTCOMES

PATH = "/api/local/metrics"
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_STARTED = time.monotonic()
_OBSERVATIONS = ("UNTESTED", "SUCCEEDED", "FAILED", "EXPIRED")
_PROVIDER_GAUGES = (
    ("configured", "configured", "Provider has the configuration required to attempt a call."),
    ("in_flight", "in_flight", "Provider calls currently in progress."),
    ("in_flight_limit", "max_in_flight", "Maximum simultaneous calls for the provider."),
)


def render(registry):
    rows = {row["id"]: row for row in registry}
    providers = [(provider.id, rows[provider.id]) for provider in PROVIDERS]
    lines = []

    def declare(name, kind, help_text):
        lines.extend((f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"))

    declare("omega_backend_uptime_seconds", "gauge", "Local backend process uptime in seconds.")
    lines.append(f"omega_backend_uptime_seconds {max(0.0, time.monotonic() - _STARTED):.9g}")

    for suffix, field, help_text in _PROVIDER_GAUGES:
        name = f"omega_provider_{suffix}"
        declare(name, "gauge", help_text)
        for provider, row in providers:
            lines.append(f'{name}{{provider="{provider}"}} {int(row[field])}')

    name = "omega_provider_observation"
    declare(name, "gauge", "One-hot state of the recent provider observation for its current configuration.")
    for provider, row in providers:
        for state in _OBSERVATIONS:
            active = int(row["observation"] == state)
            lines.append(f'{name}{{provider="{provider}",state="{state.lower()}"}} {active}')

    name = "omega_provider_requests_total"
    declare(name, "counter", "Completed calls and busy rejections since process start.")
    for provider, row in providers:
        for outcome in REQUEST_OUTCOMES:
            count = int(row["request_counts"][outcome])
            lines.append(f'{name}{{provider="{provider}",outcome="{outcome.lower()}"}} {count}')

    name = "omega_provider_request_duration_seconds_total"
    declare(name, "counter", "Cumulative elapsed seconds for completed provider calls.")
    for provider, row in providers:
        lines.append(f'{name}{{provider="{provider}"}} {float(row["request_seconds"]):.9g}')

    return ("\n".join(lines) + "\n").encode("ascii")
