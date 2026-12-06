"""Exercise the real loopback HTTP registry and signed provider gate with fixtures."""

import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_backend_owner_v1 import gate, post, signed_headers

import provider_registry
import server


REGISTRY = "/api/local/connectors"


@pytest.fixture
def routed(gate, monkeypatch):
    now = [10.0]
    monkeypatch.setattr(server, "_provider_registry", provider_registry.ProviderRegistry(clock=lambda: now[0]))
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS", "gemini,anthropic")
    monkeypatch.setenv("OMEGA_AUTO_ORDER", "gemini,anthropic")
    monkeypatch.setenv("GEMINI_API_KEY", "sensitive-fixture-value")
    monkeypatch.setenv("GEMINI_MODEL", "fixture-model-name")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "second-fixture-value")
    monkeypatch.setenv("ANTHROPIC_MODEL", "second-fixture-model")
    monkeypatch.delenv("OMEGA_LOCAL_ENABLED", raising=False)
    return gate, now


def lookup(gate, *, headers=None, route=REGISTRY):
    request = urllib.request.Request(gate[0] + route, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as response:
        return response.code, json.loads(response.read())


def run_signed(gate, provider="auto", consent=True):
    url, owner, device = gate
    data = {"message": "Merhaba", "provider": provider, "allow_external": consent}
    raw = json.dumps(data).encode("utf-8")
    return post(url, raw, signed_headers(owner, device, raw))


def gemini(gate):
    status, report = lookup(gate)
    assert status == 200 and report["schema"] == "omega.connectors.v1"
    return next(provider for provider in report["providers"] if provider["id"] == "gemini")


def valid_response():
    return {"candidates": [{"content": {"parts": [{"text": "approved fixture"}]}}]}


def test_registry_is_local_read_only_and_redacts_configuration(routed, monkeypatch):
    gate, _ = routed
    calls = []
    monkeypatch.setattr(server, "_external_json", lambda request: calls.append(request))
    status, report = lookup(gate)
    assert status == 200
    assert {item["id"] for item in report["providers"]} == {"openai", "gemini", "anthropic", "deepseek", "grok", "local", "research"}
    entry = gemini(gate)
    assert entry["configured"] and entry["observation"] == "UNTESTED"
    assert entry["credential_reference"] == "GEMINI_API_KEY"
    assert entry["last_call"] is None
    for marker in ("sensitive-fixture-value", "fixture-model-name"):
        assert marker not in json.dumps(report)
    for headers in ({"Forwarded": "for=203.0.113.1"}, {"X-Forwarded-Host": "proxy.invalid"},
                    {"Host": "proxy.invalid"}):
        assert lookup(gate, headers=headers)[0] == 403
    assert lookup(gate, route=REGISTRY + "?probe=true")[0] == 403
    assert run_signed(gate, consent=False)[0] == 403
    assert gemini(gate)["observation"] == "UNTESTED"
    assert lookup(gate, route="/api/providers")[1]["providers"][0]["id"] == "openai"
    assert not calls


def test_observation_requires_valid_response_and_current_config(routed, monkeypatch):
    gate, now = routed
    monkeypatch.setattr(server, "_external_json", lambda request: valid_response())
    assert run_signed(gate)[0] == 200
    entry = gemini(gate)
    assert (entry["observation"], entry["last_call"]) == ("SUCCEEDED", {"operation": "chat", "age_seconds": 0})
    now[0] += provider_registry.UPSTREAM_OBSERVATION_SECONDS
    assert gemini(gate)["observation"] == "EXPIRED"
    monkeypatch.setattr(server, "_external_json", lambda request: {"candidates": []})
    assert run_signed(gate)[0] == 502
    assert gemini(gate)["observation"] == "FAILED"
    monkeypatch.setenv("GEMINI_API_KEY", "changed-fixture-value")
    assert gemini(gate)["observation"] == "UNTESTED"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert gemini(gate)["configured"] is False


def test_busy_provider_denies_new_dispatch_without_fallback(routed, monkeypatch):
    gate, _ = routed
    both_started = threading.Barrier(3, timeout=3)
    release = threading.Event()
    calls = []

    def transport(request):
        calls.append(request.full_url)
        both_started.wait()
        assert release.wait(timeout=4)
        return valid_response()

    monkeypatch.setattr(server, "_external_json", transport)
    with ThreadPoolExecutor(max_workers=2) as pool:
        in_flight = [pool.submit(run_signed, gate) for _ in range(2)]
        try:
            both_started.wait()
            assert gemini(gate)["in_flight"] == gemini(gate)["max_in_flight"] == 2
            code, data = run_signed(gate)
            assert (code, data["error"]) == (429, "PROVIDER_BUSY")
            assert len(calls) == 2 and all("googleapis.com" in url for url in calls)
        finally:
            release.set()
        assert all(call.result(timeout=4)[0] == 200 for call in in_flight)
    assert gemini(gate)["in_flight"] == 0


def test_oversize_provider_response_is_not_buffered_unboundedly():
    class OversizedResponse:
        def read(self, size):
            assert size == server.MAX_UPSTREAM_BYTES + 1
            return b"x" * size

    with pytest.raises(RuntimeError, match="UPSTREAM_RESPONSE_TOO_LARGE"):
        server._read_provider_object(OversizedResponse())
