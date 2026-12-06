import json
import re
import os
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_offline_console_operating_commands(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    environment = {
        **os.environ,
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        "OMEGA_RUNTIME_DIR": str(tmp_path / "run"),
        "OPENAI_API_KEY": "offline-regression-fixture",
        "OMEGA_PUBLIC_RESEARCH_ENABLED": "true",
    }

    def run(script, *args):
        return subprocess.run(
            ["sh", str(ROOT / script), *args],
            env=environment, cwd=tmp_path, capture_output=True, text=True, timeout=5,
        )

    server_command = ["sh", str(ROOT / "start.sh"), "--local", "--port", str(port)]
    with subprocess.Popen(
        server_command, env=environment, cwd=tmp_path,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    ) as process:
        try:
            deadline = time.monotonic() + 5
            while process.poll() is None:
                status = run("status.sh")
                if status.returncode == 0:
                    break
                assert time.monotonic() < deadline, status.stderr
                time.sleep(0.05)
            if process.poll() is not None:
                raise AssertionError(process.stdout.read())
            check = run("verify.sh")
            assert check.returncode == 0, check.stderr

            second = run("start.sh", "--local", "--port", str(port))
            assert second.returncode == 1
            assert run("status.sh").returncode == 0

            # The web console must report network features as disabled even if
            # the launching shell already has them configured.
            conn = HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("GET", "/omega-console")
                page = conn.getresponse().read().decode()
            finally:
                conn.close()
            data = json.loads(re.search(r'id="omega-data" type="application/json">(.*?)</script>', page)[1])
            assert not any(provider["configured"] for provider in data["providers"])
            assert data["production_accepted"] is False

            stopped = run("stop.sh")
            assert stopped.returncode == 0, stopped.stderr
            assert process.wait(timeout=5) == 0
            assert run("status.sh").returncode == 1
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
