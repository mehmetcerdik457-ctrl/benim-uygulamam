"""Unsigned legacy routes must never use the server's provider credentials."""
import json
import urllib.error
import urllib.request

import pytest

from test_backend_owner_v1 import gate, post, signed_headers
import server


@pytest.mark.parametrize('path,body', [('/api/chat', b'{"message":"Merhaba"}'),
    ('/api/chat?legacy=1', b'{"message":"Merhaba","allow_external":true}'),
    ('/api/models', None), ('/api/models?legacy=1', None)])
def test_unsigned_routes_never_call_provider(gate, monkeypatch, path, body):
    url, owner, device = gate
    calls = []
    monkeypatch.setattr(server, 'call_openai', lambda *a: calls.append('chat') or ('mock', 'mock'))
    monkeypatch.setattr(server, 'fetch_openai_model_ids', lambda: calls.append('models') or set())
    request = urllib.request.Request(url + path, data=body)
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            status, result = response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        status, result = exc.code, json.loads(exc.read())
    assert (status, result.get('error'), calls) == (410, 'LEGACY_ROUTE_DISABLED', [])


def test_signed_route_still_works(gate):
    url, owner, device = gate
    raw = b'{"message":"Merhaba","provider":"openai","allow_external":true}'
    status, result = post(url, raw, signed_headers(owner, device, raw))
    assert (status, result.get('text')) == (200, 'SENTETIK_YANIT')
