"""Hosted candidate: only liveness and the existing dual-signed Owner API.
The local web console and legacy unsigned PWA routes are deliberately not served.
"""
import os
from http.server import ThreadingHTTPServer

import owner_auth_v1
from server import Handler


class HostedHandler(Handler):
    def do_GET(self):
        if self.path == "/api/health":
            self._send(200, {"status": "PASS", "scope": "liveness-only"})
            return
        self.close_connection = True
        self._send(404, {"error": "NOT_FOUND"})

    def do_POST(self):
        if self.path == owner_auth_v1.PATH:
            return super().do_POST()
        self.close_connection = True
        self._send(404, {"error": "NOT_FOUND"})

    def log_message(self, fmt, *args):
        # Do not log caller-controlled paths, query strings, or signed material.
        return


def main():
    port = int(os.getenv("PORT", "8080"))
    with ThreadingHTTPServer(("0.0.0.0", port), HostedHandler) as httpd:
        print("OMEGA hosted signed-only liveness server", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
