"""Run the hybrid tests against two private, disposable Docker services."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

POSTGRES = "postgres@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d"
QDRANT = "qdrant/qdrant@sha256:0fb8897412abc81d1c0430a899b9a81eb8328aa634e7242d1bc804c1fe8fe863"


def docker(*arguments, env=None):
    return subprocess.check_output(["docker", *arguments], text=True, env=env, timeout=30).strip()


def fixture_port(container, port):
    mapping = docker("port", container, f"{port}/tcp")
    prefix = "127.0.0.1:"
    if not mapping.startswith(prefix) or not mapping[len(prefix):].isdigit():
        raise RuntimeError("test fixture port must be loopback-only")
    return int(mapping[len(prefix):])


def run(model_directory):
    labels = ["--label", "omega.hybrid=fixture"]
    names = []
    suffix = secrets.token_hex(6)
    postgres_name = f"omega-hybrid-pg-{suffix}"
    qdrant_name = f"omega-hybrid-qdrant-{suffix}"
    original = secrets.token_hex(24)
    runtime = secrets.token_hex(24)
    try:
        docker(
            "run", "-d", "--pull=never", "--name", postgres_name, *labels,
            "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_DB=hybrid_fixture",
            "--tmpfs", "/var/lib/postgresql/data:rw,size=256m",
            "-p", "127.0.0.1::5432", POSTGRES,
            env=dict(os.environ, POSTGRES_PASSWORD=original),
        )
        names.append(postgres_name)
        docker(
            "run", "-d", "--pull=never", "--name", qdrant_name, *labels,
            "--tmpfs", "/qdrant/storage:rw,size=128m",
            "-p", "127.0.0.1::6333", QDRANT,
        )
        names.append(qdrant_name)
        for _ in range(60):
            ready = subprocess.run(
                ["docker", "exec", postgres_name, "pg_isready", "-h", "127.0.0.1",
                 "-U", "postgres", "-d", "hybrid_fixture"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, check=False,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("PostgreSQL test fixture not ready")
        shared = dict(host="127.0.0.1", port=fixture_port(postgres_name, 5432), dbname="hybrid_fixture")
        config = dict(
            admin=shared | dict(user="postgres", password=original),
            runtime=shared | dict(user="hybrid_fixture_app", password=runtime),
            qdrant_port=fixture_port(qdrant_name, 6333),
            model_dir=str(model_directory.resolve(strict=True)),
        )
        with tempfile.TemporaryDirectory(prefix="omega-hybrid-") as private:
            path = Path(private, "fixture.json")
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                json.dump(config, file)
            # The tests must use these local fixtures rather than libpq environment discovery.
            clean_environment = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=short", "tests/test_hybrid_retrieval.py"],
                env=clean_environment | {"OMEGA_HYBRID_TEST_CONFIG": str(path)},
                cwd=Path(__file__).resolve().parents[1], timeout=120, check=False,
            )
        return result.returncode
    finally:
        if names:
            subprocess.run(
                ["docker", "rm", "-f", *names], stdout=subprocess.DEVNULL, timeout=30, check=False
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-directory", required=True, type=Path)
    args = parser.parse_args()
    return run(args.model_directory)


if __name__ == "__main__":
    raise SystemExit(main())
