"""Loopback-only Prometheus export and privacy checks."""

import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from test_backend_owner_v1 import gate
from test_omega_hosted_server import hosted
from test_provider_registry import routed, run_signed, valid_response

import local_metrics
import provider_registry
import server


def fetch(base, *, path=local_metrics.PATH, headers=None):
    request = urllib.request.Request(base + path, headers=headers or {})
    try:
        response = urllib.request.urlopen(request, timeout=3)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.code, response.headers, response.read().decode()


def samples(text):
    return {name: float(value) for name, value in
            (line.split() for line in text.splitlines() if not line.startswith("#"))}


def test_metrics_report_real_provider_outcomes_with_fixed_labels(routed, monkeypatch):
    gate, clock = routed
    base, _, _ = gate
    status, headers, text = fetch(base)
    assert status == 200
    assert headers["Content-Type"] == local_metrics.CONTENT_TYPE
    assert headers["Cache-Control"] == "no-store"
    assert text.endswith("\n")
    assert "# TYPE omega_provider_requests_total counter\n" in text
    assert "# TYPE omega_provider_in_flight gauge\n" in text
    initial = samples(text)
    provider_ids = set(provider_registry.BY_ID)
    assert initial["omega_backend_uptime_seconds"] >= 0
    assert len(initial) == 1 + len(provider_ids) * (3 + 4 + 3 + 1)
    assert initial['omega_provider_configured{provider="gemini"}'] == 1
    assert initial['omega_provider_observation{provider="gemini",state="untested"}'] == 1

    def success(request):
        clock[0] += 0.25
        return valid_response()

    def failure(request):
        clock[0] += 0.5
        raise RuntimeError("fixture-private-upstream-detail")

    monkeypatch.setattr(server, "_external_json", success)
    assert run_signed(gate)[0] == 200
    monkeypatch.setattr(server, "_external_json", failure)
    assert run_signed(gate)[0] == 502
    status, _, text = fetch(base)
    assert status == 200
    updated = samples(text)
    assert set(initial) == set(updated)
    assert updated['omega_provider_requests_total{provider="gemini",outcome="succeeded"}'] == 1
    assert updated['omega_provider_requests_total{provider="gemini",outcome="failed"}'] == 1
    assert updated['omega_provider_observation{provider="gemini",state="failed"}'] == 1
    assert updated['omega_provider_request_duration_seconds_total{provider="gemini"}'] == 0.75
    for private in ("GEMINI_API_KEY", "sensitive-fixture-value", "fixture-model-name",
                    "fixture-private-upstream-detail", "Merhaba", "nonce.sqlite", "/api/"):
        assert private not in text

    clock[0] += provider_registry.UPSTREAM_OBSERVATION_SECONDS
    assert samples(fetch(base)[2])['omega_provider_observation{provider="gemini",state="expired"}'] == 1
    monkeypatch.setenv("GEMINI_API_KEY", "rotated-synthetic")
    rotated = samples(fetch(base)[2])
    assert rotated['omega_provider_observation{provider="gemini",state="untested"}'] == 1
    assert rotated['omega_provider_requests_total{provider="gemini",outcome="failed"}'] == 1


def test_metrics_observe_busy_rejection_without_counting_a_third_call(routed):
    gate, _ = routed
    registry = server._provider_registry
    config = provider_registry.external_config("gemini")
    with registry.request("gemini", config, "chat"), registry.request("gemini", config, "chat"):
        with pytest.raises(provider_registry.ProviderBusy):
            with registry.request("gemini", config, "chat"):
                pytest.fail("busy provider accepted a third call")
        active = samples(fetch(gate[0])[2])
    assert active['omega_provider_in_flight{provider="gemini"}'] == 2
    assert active['omega_provider_requests_total{provider="gemini",outcome="busy"}'] == 1
    assert active['omega_provider_requests_total{provider="gemini",outcome="succeeded"}'] == 0
    completed = samples(fetch(gate[0])[2])
    assert completed['omega_provider_in_flight{provider="gemini"}'] == 0
    assert completed['omega_provider_requests_total{provider="gemini",outcome="succeeded"}'] == 2


def test_metrics_deny_untrusted_hosts_forwarding_and_queries(gate, capsys):
    base, _, _ = gate
    for headers in ({"Host": "untrusted.invalid"}, {"Forwarded": "for=203.0.113.2"},
                    {"X-Forwarded-For": "127.0.0.1"}):
        assert fetch(base, headers=headers)[0] == 403
    assert fetch(base, path=local_metrics.PATH + "?q=fixture-query-secret")[0] == 403
    assert "fixture-query-secret" not in capsys.readouterr().out


def test_metrics_deny_wildcard_bind_even_for_loopback_peer():
    with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
        # The real socket remains isolated while testing the bind-metadata check.
        httpd.server_address = ("0.0.0.0", httpd.server_port)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            assert fetch(f"http://127.0.0.1:{httpd.server_port}")[0] == 403
        finally:
            httpd.shutdown()
            thread.join(timeout=3)


def test_hosted_handler_has_no_metrics_endpoint(hosted):
    assert fetch(hosted[0])[0] == 404
