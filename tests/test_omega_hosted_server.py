"""The hosted entrypoint exposes no legacy unsigned provider surface."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest
from test_backend_owner_v1 import gate, signed_headers
from hosted_server import HostedHandler
import owner_auth_v1


@pytest.fixture
def hosted(gate):
    _, owner, device = gate
    with ThreadingHTTPServer(("127.0.0.1", 0), HostedHandler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield "http://127.0.0.1:" + str(httpd.server_port), owner, device
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


def request(base, path, raw=None, headers=None):
    req = urllib.request.Request(base + path, data=raw, headers=headers or {})
    try:
        response = urllib.request.urlopen(req, timeout=4)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.code, json.loads(response.read())


def test_hosted_only_liveness_and_signed_route(hosted):
    base, owner, device = hosted
    raw = b'{"message":"Merhaba","provider":"openai","allow_external":true}'
    assert request(base, "/api/health") == (200, {"status":"PASS","scope":"liveness-only"})
    for path in ("/omega-console", "/api/models", "/api/providers", "/api/vault/status"):
        assert request(base, path) == (404, {"error":"NOT_FOUND"})
    assert request(base, "/api/chat", raw) == (404, {"error":"NOT_FOUND"})
    assert request(base, owner_auth_v1.PATH + "?q=1", raw) == (404, {"error":"NOT_FOUND"})
    assert request(base, owner_auth_v1.PATH, raw)[0] == 403
    # The existing gate fixture supplies independent synthetic P-256 keys and a fake upstream.
    headers = signed_headers(owner, device, raw)
    status, body = request(base, owner_auth_v1.PATH, raw, headers)
    assert status == 200 and body["text"] == "SENTETIK_YANIT"
    assert request(base, owner_auth_v1.PATH, raw, headers)[0] == 403
