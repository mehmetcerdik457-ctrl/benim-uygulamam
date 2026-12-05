"""Additional attachment-shape matrix for PROJECT OMEGA audit 004.

Uses only a sentinel key and a monkeypatched provider; no real network/provider calls.
"""
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import server
from test_backend_owner_v1 import gate, signed_headers


def post_chat(gate, attachments_json):
    url, owner, device = gate
    body = (
        '{"message":"hello","allow_external":true,"attachments":'
        + attachments_json
        + "}"
    ).encode("utf-8")
    req = urllib.request.Request(
        url + "/api/v1/owner/chat",
        data=body,
        method="POST",
        headers=signed_headers(owner, device, body),
    )
    try:
        with urllib.request.urlopen(req, timeout=2) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


@pytest.mark.parametrize(
    ("value", "expected_status", "expected_error"),
    [
        ("null", 400, "ATTACHMENTS_DENIED"),
        ("{}", 400, "ATTACHMENTS_DENIED"),
        ("false", 400, "ATTACHMENTS_DENIED"),
        ("0", 400, "ATTACHMENTS_DENIED"),
        ('""', 400, "ATTACHMENTS_DENIED"),
        ("[]", 200, None),
        ('[{"name":"note.txt","type":"text/plain"}]', 200, None),
    ],
)
def test_attachments_json_shape_matrix(
    gate, monkeypatch, value, expected_status, expected_error
):
    calls = []

    def fake_provider(message, attachments):
        calls.append((message, attachments))
        return "mocked response", "mock-model"

    monkeypatch.setattr(server, "call_openai", fake_provider)
    status, body = post_chat(gate, value)
    payload = json.loads(body)

    assert status == expected_status
    if expected_error:
        assert payload["error"] == expected_error
        assert calls == []
    else:
        assert payload["text"] == "mocked response"
        assert len(calls) == 1
        if value == "[]":
            assert calls[0][1] == []
        else:
            assert isinstance(calls[0][1], list)
