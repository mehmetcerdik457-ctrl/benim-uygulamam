"""Launch a private copy of the files bound by a trusted release manifest."""

import argparse
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import signal
import stat
import subprocess
import tempfile

MANIFEST = "SHA256SUMS.txt"
MAX_MANIFEST = 1024 * 1024
MAX_FILES = 4096
MAX_TOTAL = 256 * 1024 * 1024
REQUIRED = {"install.sh", "start.sh", "scripts/local-console.sh", "backend/local_console.py"}
DIRECTORY_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def run_stage(command, folder, stop_signal):
    if stop_signal:
        return 128 + stop_signal[0]
    environment = {name: os.environ[name] for name in ("PATH", "HOME", "OMEGA_RUNTIME_DIR") if name in os.environ}
    with subprocess.Popen(command, cwd=folder, env=environment, start_new_session=True) as process:
        while not stop_signal:
            try:
                return process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                continue
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=3)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        return 128 + stop_signal[0]


def open_component(stack, name, flags, dir_fd=None):
    fd = os.open(name, flags, dir_fd=dir_fd)
    stack.callback(os.close, fd)
    return fd


def read_manifest(root_fd, trusted_digest):
    with ExitStack() as stack:
        fd = open_component(stack, MANIFEST, FILE_FLAGS, root_fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_MANIFEST:
            raise ValueError("Invalid manifest file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(MAX_MANIFEST + 1)
    if len(raw) != info.st_size or hashlib.sha256(raw).hexdigest() != trusted_digest:
        raise ValueError("Manifest digest mismatch")

    entries = {}
    for line in raw.decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](.{1,240})", line)
        if match is None:
            raise ValueError("Invalid manifest entry")
        digest, name = match.groups()
        path = PurePosixPath(name)
        if (path.is_absolute() or path.as_posix() != name or ".." in path.parts
                or path.as_posix() == "." or chr(92) in name or any(ord(char) < 32 for char in name)
                or name == MANIFEST or name in entries or len(path.parts) > 16):
            raise ValueError("Invalid manifest path")
        entries[name] = digest
        if len(entries) > MAX_FILES:
            raise ValueError("Too many manifest entries")
    if not REQUIRED <= entries.keys():
        raise ValueError("Manifest omits a launch file")
    return entries


def copy_file(root_fd, name, expected, target, remaining):
    parts = PurePosixPath(name).parts
    with ExitStack() as stack:
        parent = root_fd
        for component in parts[:-1]:
            parent = open_component(stack, component, DIRECTORY_FLAGS, parent)
        fd = open_component(stack, parts[-1], FILE_FLAGS, parent)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > remaining:
            raise ValueError("Invalid package file")
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        length = 0
        with os.fdopen(fd, "rb", closefd=False) as stream, target.open("xb") as output:
            while block := stream.read(min(1024 * 1024, remaining + 1)):
                remaining -= len(block)
                length += len(block)
                if remaining < 0:
                    raise ValueError("Package exceeds size limit")
                digest.update(block)
                output.write(block)
        if length != info.st_size or digest.hexdigest() != expected:
            raise ValueError("Package file digest mismatch")
    return remaining


def verify_copy(source, target, trusted_digest):
    if not re.fullmatch(r"[0-9a-f]{64}", trusted_digest):
        raise ValueError("Invalid expected digest")
    source = source.absolute()
    if ".." in source.parts:
        raise ValueError("Invalid bundle path")
    with ExitStack() as stack:
        root = open_component(stack, "/", DIRECTORY_FLAGS)
        for name in source.parts[1:]:
            root = open_component(stack, name, DIRECTORY_FLAGS, root)
        entries = read_manifest(root, trusted_digest)
        remaining = MAX_TOTAL
        for name, expected in entries.items():
            remaining = copy_file(root, name, expected, target / name, remaining)
    return len(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("manifest_sha256")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Port 1024–65535 aralığında olmalı")
    stop_signal = []

    def terminate(signum, _frame):
        if not stop_signal:
            stop_signal.append(signum)

    handlers = {kind: signal.signal(kind, terminate) for kind in (signal.SIGTERM, signal.SIGINT)}
    try:
        with tempfile.TemporaryDirectory(prefix="omega-verified-rollback-") as folder:
            count = verify_copy(args.source, Path(folder), args.manifest_sha256)
            print(f"Önceki sürüm doğrulandı. Dosya sayısı {count}.", flush=True)
            if args.verify_only:
                return 128 + stop_signal[0] if stop_signal else 0
            setup = run_stage(["sh", "install.sh"], folder, stop_signal)
            if setup:
                return setup if setup > 0 else 128 - setup
            status = run_stage(["sh", "start.sh", "--local", "--port", str(args.port)], folder, stop_signal)
            return status if status >= 0 else 128 - status
    except (OSError, ValueError):
        parser.exit(1, "Önceki sürüm paketi doğrulanamadı veya başlatılamadı.\n")
    finally:
        for kind, handler in handlers.items():
            signal.signal(kind, handler)


if __name__ == "__main__":
    raise SystemExit(main())
