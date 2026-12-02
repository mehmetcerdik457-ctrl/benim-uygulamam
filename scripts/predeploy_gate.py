"""Credential-free, local HTTP smoke test for the hosted Railway candidate."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]


def smoke():
    sys.path.insert(0, str(ROOT / "backend"))
    import owner_auth_v1
    from hosted_server import HostedHandler
    if owner_auth_v1.configured():
        raise RuntimeError("SMOKE_MUST_NOT_HAVE_OWNER_CREDENTIALS")
    with ThreadingHTTPServer(("127.0.0.1", 0), HostedHandler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = "http://127.0.0.1:" + str(httpd.server_port)

        def check(path, method, expected_status, expected_payload):
            data = b'{"message":"synthetic preflight"}' if method == "POST" else None
            req = urllib.request.Request(base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
            try:
                response = urllib.request.urlopen(req, timeout=4)
            except urllib.error.HTTPError as exc:
                response = exc
            with response:
                status, payload = response.code, json.loads(response.read())
            if status != expected_status or any(payload.get(k) != v for k, v in expected_payload.items()):
                raise RuntimeError("PREFLIGHT_FAILED: " + method + " " + path)

        try:
            check("/api/health", "GET", 200, {"status":"PASS","scope":"liveness-only"})
            check("/omega-console", "GET", 404, {"error":"NOT_FOUND"})
            check("/api/models", "GET", 404, {"error":"NOT_FOUND"})
            check("/api/chat", "POST", 404, {"error":"NOT_FOUND"})
            check(owner_auth_v1.PATH + "?x=1", "POST", 404, {"error":"NOT_FOUND"})
            check(owner_auth_v1.PATH, "POST", 503, {"error":"OWNER_IDENTITY_NOT_PROVISIONED"})
            print("OMEGA hosted preflight: 6/6 PASS (no provider calls)", flush=True)
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:] == ["--isolated-smoke"]:
        smoke()
    else:
        # Do not pass production credentials, proxies or model settings to the smoke child.
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--isolated-smoke"],
                       cwd=ROOT, env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"},
                       check=True, timeout=30)
