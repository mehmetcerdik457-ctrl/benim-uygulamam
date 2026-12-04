"""Archive capture regressions use local fixtures; no database is required."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import omega_archive_snapshot as archive


ROOT = Path(__file__).resolve().parents[1]
TEST_DATA = b"PGDMP disposable snapshot fixture"
DIGEST = hashlib.sha256(TEST_DATA).hexdigest()


def test_capture_preserves_exact_bytes_and_private_permissions(tmp_path):
    source = tmp_path / "source.dump"
    destination = tmp_path / "capture.dump"
    source.write_bytes(TEST_DATA)

    archive.snapshot(source, destination, DIGEST)

    assert destination.read_bytes() == TEST_DATA
    assert destination.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        archive.snapshot(source, destination, DIGEST)
    assert destination.read_bytes() == TEST_DATA


def test_mismatch_drops_private_capture(tmp_path):
    source = tmp_path / "source.dump"
    destination = tmp_path / "capture.dump"
    source.write_bytes(TEST_DATA)

    with pytest.raises(archive.ArchiveError, match="eşleşmiyor"):
        archive.snapshot(source, destination, "1" * 64)

    assert not destination.exists()
    assert source.read_bytes() == TEST_DATA


def test_replaced_archive_is_rejected_even_if_open_bytes_match(tmp_path, monkeypatch):
    source = tmp_path / "source.dump"
    replacement = tmp_path / "replacement.dump"
    destination = tmp_path / "capture.dump"
    source.write_bytes(TEST_DATA)
    replacement.write_bytes(TEST_DATA)
    original_copy = archive._copy_and_hash

    def replace_after_read(file, target):
        result = original_copy(file, target)
        replacement.replace(source)
        return result

    monkeypatch.setattr(archive, "_copy_and_hash", replace_after_read)
    with pytest.raises(archive.ArchiveError, match="değişti"):
        archive.snapshot(source, destination, DIGEST)
    assert not destination.exists()


@pytest.mark.parametrize("kind", ["symlink", "fifo", "oversized"])
def test_restore_rejects_invalid_archive_before_contacting_docker(tmp_path, kind):
    source = tmp_path / "source.dump"
    if kind == "symlink":
        actual = tmp_path / "actual.dump"
        actual.write_bytes(TEST_DATA)
        source.symlink_to(actual)
    elif kind == "fifo":
        os.mkfifo(source)
    else:
        # A sparse fixture exceeds the declared limit without consuming disk.
        with source.open("wb") as handle:
            handle.truncate(archive.MAX_ARCHIVE_BYTES + 1)

    fake_docker = tmp_path / "docker"
    fake_docker.write_text("#!/bin/sh\nprintf 'DOCKER_REACHED\\n' >&2\nexit 99\n")
    fake_docker.chmod(0o700)
    result = subprocess.run(
        ["bash", str(ROOT / "restore.sh"), str(source), "omega_restore_fixture", DIGEST],
        cwd=ROOT,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"]},
        capture_output=True,
        text=True,
        timeout=4,
    )
    assert result.returncode == 1
    assert "Arşiv" in result.stderr or "arşiv" in result.stderr
    assert "DOCKER_REACHED" not in result.stderr


def test_backup_stream_stops_at_limit(monkeypatch, tmp_path):
    monkeypatch.setattr(archive, "MAX_ARCHIVE_BYTES", 8)
    monkeypatch.setattr(archive, "BLOCK_BYTES", 4)
    source = tmp_path / "synthetic-pg-dump"
    target = tmp_path / "capture"
    source.write_bytes(TEST_DATA)
    with source.open("rb") as reader, target.open("wb") as writer:
        with pytest.raises(archive.ArchiveError, match="sınırını"):
            archive._copy_and_hash(reader, writer)
    assert target.stat().st_size == 8


def test_stream_cli_passes_exact_fixture_bytes():
    result = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts" / "omega_archive_snapshot.py"), "stream"],
        input=TEST_DATA,
        capture_output=True,
        timeout=4,
        check=True,
    )
    assert result.stdout == TEST_DATA
