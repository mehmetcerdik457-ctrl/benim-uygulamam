import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest

from scripts.local_rollback import MANIFEST, REQUIRED, verify_copy


def write_bundle(root, omitted=None):
    root.mkdir()
    lines = []
    for name in sorted(REQUIRED):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"fixture for {name}\n")
        if name != omitted:
            lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}\n")
    raw = "".join(lines).encode()
    (root / MANIFEST).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def test_snapshot_only_includes_verified_files(tmp_path):
    source, target = tmp_path / "package", tmp_path / "copy"
    target.mkdir()
    expected = write_bundle(source)
    (source / "unlisted.py").write_text("extra fixture")
    assert verify_copy(source, target, expected) == len(REQUIRED)
    assert not (target / "unlisted.py").exists()
    assert (target / "start.sh").read_bytes() == (source / "start.sh").read_bytes()


@pytest.mark.parametrize("change", ["digest", "contents", "symlink", "duplicate", "outside", "omitted"])
def test_invalid_package_stops_before_launch(tmp_path, change):
    source = tmp_path / "package"
    digest = write_bundle(source, omitted="start.sh" if change == "omitted" else None)
    if change == "digest":
        digest = "0" * 64
    elif change == "contents":
        (source / "start.sh").write_text("changed fixture")
    elif change == "symlink":
        original = source / "start.sh"
        renamed = source / "original.sh"
        original.rename(renamed)
        original.symlink_to(renamed)
    elif change in {"duplicate", "outside"}:
        manifest = source / MANIFEST
        raw = manifest.read_bytes()
        raw += raw.splitlines()[0] + b"\n" if change == "duplicate" else b"0" * 64 + b"  ../unlisted\n"
        manifest.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
    script = Path(__file__).resolve().parents[1] / "scripts/local_rollback.py"
    result = subprocess.run([sys.executable, script, source, digest, "--verify-only"], capture_output=True)
    assert result.returncode == 1
    assert b"Traceback" not in result.stderr


def test_term_stops_child_and_removes_verified_copy(tmp_path):
    source = tmp_path / "package"
    write_bundle(source)
    (source / "install.sh").write_text('test -z "${PYTHONPATH+x}"\n')
    (source / "start.sh").write_text('printf "%s\\n" "$PWD"; exec sleep 60\n')
    raw = "".join(f"{hashlib.sha256((source / name).read_bytes()).hexdigest()}  {name}\n"
                  for name in sorted(REQUIRED)).encode()
    (source / MANIFEST).write_bytes(raw)
    script = Path(__file__).resolve().parents[1] / "scripts/local_rollback.py"
    process = subprocess.Popen(
        [sys.executable, script, source, hashlib.sha256(raw).hexdigest()],
        env={**os.environ, "PYTHONPATH": "untrusted-fixture-directory"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        assert process.stdout.readline().startswith("Önceki sürüm doğrulandı")
        started = process.stdout.readline().strip()
        assert started
        directory = Path(started)
        assert directory.is_dir()
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 128 + signal.SIGTERM
        assert not directory.exists()
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
