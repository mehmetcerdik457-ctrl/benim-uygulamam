"""Run and check the offline OMEGA console on the current user's device."""

import argparse
import fcntl
import json
import os
import selectors
import socket
import stat
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from server import Handler


def control_path():
    home = Path(os.environ["HOME"])
    directory = Path(os.environ.get("OMEGA_RUNTIME_DIR") or home / ".local/state/project-omega")
    if not directory.is_absolute():
        raise ValueError("OMEGA_RUNTIME_DIR mutlak bir yol olmalı")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Çalışma dizini size ait ve 0700 izinli olmalı")
    return directory / "console.sock"


def serve(path, port):
    lock_fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.is_socket() and not path.is_symlink():
            path.unlink()
        with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
            with socket.socket(socket.AF_UNIX) as control, selectors.DefaultSelector() as events:
                control.bind(str(path))
                try:
                    control.listen(4)
                    events.register(control, selectors.EVENT_READ)
                    events.register(server, selectors.EVENT_READ)
                    print(f"OMEGA Kontrol Merkezi http://127.0.0.1:{server.server_port}/omega-console", flush=True)
                    while True:
                        for key, _ in events.select():
                            if key.fileobj is server:
                                server.handle_request()
                                continue
                            with control.accept()[0] as client:
                                client.settimeout(1)
                                try:
                                    command = client.recv(1)
                                    if command == b"Q":
                                        client.sendall(b"STOPPED\n")
                                        return
                                    if command == b"S":
                                        client.sendall(f"{server.server_port}\n".encode("ascii"))
                                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                                    continue
                finally:
                    path.unlink()
    finally:
        os.close(lock_fd)


def request_control(path, command):
    with socket.socket(socket.AF_UNIX) as control:
        control.settimeout(3)
        control.connect(str(path))
        control.sendall(command)
        with control.makefile("rb") as reply:
            return reply.readline(32).strip()


def request_http(port, method, path, body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request(method, path, body)
        response = connection.getresponse()
        return response.status, response.headers, response.read(512 * 1024)
    finally:
        connection.close()


def check(path, verify):
    port = int(request_control(path, b"S"))
    status, _, body = request_http(port, "GET", "/api/health")
    health = json.loads(body)
    if status != 200 or health.get("status") != "PASS" or health.get("provider_configured") is not False:
        raise ValueError("Çevrimdışı sağlık kontrolü başarısız")
    if verify:
        status, headers, page = request_http(port, "GET", "/omega-console")
        if (status != 200 or b"OMEGA Kontrol Merkezi" not in page
                or "connect-src 'self'" not in headers.get("Content-Security-Policy", "")):
            raise ValueError("Türkçe konsol veya içerik güvenliği politikası doğrulanamadı")
        status, _, body = request_http(port, "GET", "/api/local/connectors")
        registry = json.loads(body)
        if (status != 200 or registry.get("schema") != "omega.connectors.v1"
                or not registry.get("providers")
                or any(p["configured"] or p["observation"] != "UNTESTED" for p in registry["providers"])):
            raise ValueError("Çevrimdışı bağlantı kaydı doğrulanamadı")
        for route, expected_status, error in (("/api/chat", 410, "LEGACY_ROUTE_DISABLED"),
                             ("/api/v1/owner/chat", 503, "OWNER_IDENTITY_NOT_PROVISIONED")):
            status, _, body = request_http(port, "POST", route, b'{"message":"test"}')
            if status != expected_status or json.loads(body).get("error") != error:
                raise ValueError(f"Çevrimdışı erişim denetimi başarısız ({route})")
    print(f"PASS http://127.0.0.1:{port}/omega-console")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "status", "verify", "stop"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        path = control_path()
        if args.action == "start":
            if not 1024 <= args.port <= 65535:
                raise ValueError("Port 1024–65535 aralığında olmalı")
            serve(path, args.port)
        elif args.action == "stop":
            if request_control(path, b"Q") != b"STOPPED":
                raise ValueError("Durdurma yanıtı doğrulanamadı")
        else:
            check(path, args.action == "verify")
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        parser.exit(1, f"OMEGA {args.action}: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
