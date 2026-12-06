"""Local web console must not bypass the existing signed Owner endpoint."""
import json
import re
import urllib.request
import urllib.error
from test_backend_owner_v1 import gate, signed_headers, post

def test_console_local_and_evidence_backed(gate, monkeypatch):
    url, _, _ = gate
    monkeypatch.setenv("GEMINI_API_KEY", "PRIVATE_TEST_SENTINEL")
    monkeypatch.setenv("GEMINI_MODEL", "fixture-model")
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS", "gemini")
    with urllib.request.urlopen(url + "/omega-console", timeout=3) as response:
        assert response.status == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert "connect-src 'self'" in response.headers["Content-Security-Policy"]
        page = response.read().decode()
    assert "OMEGA Kontrol Merkezi" in page
    assert "PRIVATE_TEST_SENTINEL" not in page and "fixture-model" not in page
    data = json.loads(re.search(r'<script id="omega-data" type="application/json">(.*?)</script>', page).group(1))
    assert len(data["findings"]) == 100
    assert data["verified"] == 0 and data["production_accepted"] is False
    gemini = next(provider for provider in data["providers"] if provider["id"] == "gemini")
    assert (gemini["name"], gemini["configured"], gemini["credential_reference"]) == ("Gemini", True, "GEMINI_API_KEY")
    assert post(url, b'{"message":"Merhaba"}', {"Content-Type":"application/json"})[0] == 403

def test_console_rejects_untrusted_host(gate):
    url, _, _ = gate
    req = urllib.request.Request(url + "/omega-console", headers={"Host":"untrusted.invalid"})
    try:
        urllib.request.urlopen(req, timeout=3)
    except urllib.error.HTTPError as exc:
        assert exc.code == 403
    else:
        raise AssertionError("untrusted Host accepted")
