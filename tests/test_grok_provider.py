"""Grok candidate: signed owner gate, synthetic transport, no paid calls."""
import json

import pytest
import provider_registry
import server
from test_backend_owner_v1 import gate
from test_provider_registry import routed, run_signed, lookup


def configure(monkeypatch):
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS", "grok")
    monkeypatch.setenv("OMEGA_AUTO_ORDER", "grok")
    monkeypatch.setenv("XAI_API_KEY", "synthetic-only-key")
    monkeypatch.setenv("GROK_MODEL", "grok-4.7")


def response():
    return {"status": "completed", "output": [
        {"type": "reasoning", "encrypted_content": "do-not-return"},
        {"type": "message", "role": "assistant",
         "content": [{"type": "output_text", "text": "fixture answer"}]}
    ]}


@pytest.mark.parametrize("provider", ["grok", "auto"])
def test_grok_signed_route(routed, monkeypatch, provider):
    gate, _ = routed
    configure(monkeypatch)
    calls = []
    def transport(req):
        calls.append(req)
        return response()
    monkeypatch.setattr(server, "_external_json", transport)
    status, result = run_signed(gate, provider=provider)
    assert status == 200
    assert len(calls) == 1
    assert calls[0].full_url == "https://api.x.ai/v1/responses"
    assert calls[0].get_header("Authorization") == "Bearer synthetic-only-key"
    payload = json.loads(calls[0].data)
    assert payload["store"] is False and payload["max_output_tokens"] == 1024
    assert "tools" not in payload
    assert "fixture answer" in json.dumps(result)
    assert "do-not-return" not in json.dumps(result)
    _, registry = lookup(gate)
    item = next(p for p in registry["providers"] if p["id"] == "grok")
    assert item["observation"] == "SUCCEEDED"
    assert "synthetic-only-key" not in json.dumps(registry)


def test_grok_denies_without_consent_or_config(routed, monkeypatch):
    gate, _ = routed
    configure(monkeypatch)
    calls = []
    monkeypatch.setattr(server, "_external_json", lambda req: calls.append(req))
    assert run_signed(gate, provider="grok", consent=False)[0] == 403
    monkeypatch.delenv("XAI_API_KEY")
    assert run_signed(gate, provider="grok")[0] == 503
    assert not calls


@pytest.mark.parametrize("bad", [{"status": "incomplete", "output": []},
                                 {"status": "completed", "output": []},
                                 {"status": "completed", "output": [
                                     {"type": "function_call", "name": "execute"}]}])
def test_grok_invalid_response_no_fallback(routed, monkeypatch, bad):
    gate, _ = routed
    configure(monkeypatch)
    calls = []
    def transport(req):
        calls.append(req)
        return bad
    monkeypatch.setattr(server, "_external_json", transport)
    assert run_signed(gate, provider="grok")[0] == 502
    assert len(calls) == 1
