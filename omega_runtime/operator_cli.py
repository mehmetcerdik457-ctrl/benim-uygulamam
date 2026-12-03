"""Offline operator console for the V34 approval-gated integrity queue."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHA256 = re.compile("[0-9a-f]{64}")
JOB_ID = re.compile("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
SOURCE_CATALOG_SHA256 = "0235e9b1fce5874fd127e398d6f917179c639b5ddb245f2249b9df6913b7c608"
PATCHED_QUEUE_SHA256 = "125c69fbdce826631f76aba5f1a76cdfcd07915b5cd9dc1bccf6d1b544fb2779"


def existing_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1):
        raise PermissionError("Görev durum dosyası özel, normal ve size ait olmalı")
    return info


def private_state(path):
    directory = Path(path)
    if not directory.is_absolute():
        raise ValueError("Görev durum dizini mutlak bir yol olmalı")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Görev durum dizini size ait ve 0700 izinli olmalı")
    for name in ("tasks.sqlite3", "tasks.sqlite3-wal", "tasks.sqlite3-shm", "paused", "worker.lock"):
        try:
            existing_file(directory / name)
        except FileNotFoundError:
            pass
    return directory


def load_coordinator():
    for runtime in (ROOT / "omega_runtime/v34_candidate", ROOT / "v34_runtime_candidate"):
        if runtime.exists():
            break
    else:
        raise ValueError("V34 kaynak dışa aktarımı bulunamadı. Doğrulanmış teslim paketini kullanın.")

    manifest_path = runtime / "runtime_manifest.json"
    if runtime.is_symlink() or manifest_path.is_symlink():
        raise ValueError("V34 kaynak yolu sembolik bağlantı olamaz")
    catalog = (ROOT / "evidence/omega_v34_source_manifest.json").read_bytes()
    if hashlib.sha256(catalog).hexdigest() != SOURCE_CATALOG_SHA256:
        raise ValueError("V34 kaynak kataloğu eşleşmiyor")
    expected = {item["path"]: item["sha256"] for item in json.loads(catalog)["source_manifest"]
                if Path(item["path"]).name == item["path"]}
    expected["omega_postgres.py"] = PATCHED_QUEUE_SHA256
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != "omega.runtime-candidate.v1":
        raise ValueError("V34 kaynak manifesti geçersiz")
    verified = set()
    for item in manifest["files"]:
        name = item["path"]
        source = runtime / name
        if (expected.get(name) != item["sha256"] or name in verified or source.is_symlink()
                or not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]):
            raise ValueError("V34 kaynak bütünlüğü doğrulanamadı")
        verified.add(name)

    if verified != set(expected) or {entry.name for entry in runtime.iterdir()} != verified | {manifest_path.name}:
        raise ValueError("V34 Python kaynak listesi doğrulanamadı")
    sys.path[:0] = [str(runtime), str(ROOT)]
    from omega_runtime.lanes import Lane, LaneCoordinator
    return Lane, LaneCoordinator


def run(args):
    state = private_state(args.state_dir)
    marker = state / "paused"
    if args.action == "pause":
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            existing_file(marker)
        else:
            os.close(fd)
        return {"paused": True}
    if args.action == "resume":
        marker.unlink(missing_ok=True)
        return {"paused": False}

    owner = f"local-user-{os.getuid()}"
    Lane, LaneCoordinator = load_coordinator()
    coordinator = LaneCoordinator(state / "tasks.sqlite3", owner, stop_requested=marker.exists)
    try:
        if args.action == "submit":
            raw = sys.stdin.buffer.read(1025)
            if len(raw) > 1024:
                raise ValueError("Test girdisi 1024 baytı aşamaz")
            text = raw.decode("utf-8").removesuffix("\n")
            if not text:
                raise ValueError("Genel test metni gerekli")
            return coordinator.submit(owner, Lane.CODE_EXECUTION, args.idempotency_key, text)
        if args.action == "list":
            return {**coordinator.list_jobs(owner, limit=args.limit, after=args.after), "paused": marker.exists()}
        if args.action == "inspect":
            return coordinator.describe(owner, args.job_id)
        if args.action == "approve":
            coordinator.approve(owner, args.job_id, expected_sha256=args.expected_sha256)
            return coordinator.describe(owner, args.job_id)
        if args.action == "cancel":
            coordinator.cancel(owner, args.job_id)
            return coordinator.describe(owner, args.job_id)

        fd = os.open(state / "worker.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return coordinator.run_batch(owner, max_steps=args.max_steps, max_seconds=args.max_seconds)
        finally:
            os.close(fd)
    finally:
        coordinator.close()


def checked(pattern, message):
    def parse(value):
        if not pattern.fullmatch(value):
            raise argparse.ArgumentTypeError(message)
        return value
    return parse


def main():
    parser = argparse.ArgumentParser(description="OMEGA yerel onaylı bütünlük kuyruğu")
    parser.add_argument("--state-dir", required=True, help="Mutlak ve özel durum dizini")
    commands = parser.add_subparsers(dest="action", required=True)
    job_id = checked(JOB_ID, "Geçersiz görev kimliği")
    submit = commands.add_parser("submit", help="Genel test metnini stdin üzerinden al")
    submit.add_argument("--idempotency-key", required=True,
                        type=checked(re.compile("[A-Za-z0-9_-]{1,128}"), "Geçersiz istek anahtarı"))
    page = commands.add_parser("list", help="Görevleri sınırlı sayfalar halinde göster")
    page.add_argument("--limit", type=int, default=20)
    page.add_argument("--after", type=job_id)
    for action in ("inspect", "approve", "cancel"):
        command = commands.add_parser(action)
        command.add_argument("job_id", type=job_id)
        if action == "approve":
            command.add_argument("--expected-sha256", required=True,
                                 type=checked(SHA256, "Geçersiz plan özeti"))
    batch = commands.add_parser("run", help="Onaylı görevleri sınırlı bir grupta çalıştır")
    batch.add_argument("--max-steps", type=int, default=1)
    batch.add_argument("--max-seconds", type=float, default=5.0)
    commands.add_parser("pause", help="Sonraki görev başlatmalarını kalıcı olarak duraklat")
    commands.add_parser("resume", help="Duraklatmayı kaldır")
    args = parser.parse_args()

    os.umask(0o077)
    try:
        result = run(args)
    except BlockingIOError:
        parser.exit(1, "OMEGA: Bu durum dizininde başka bir yürütücü çalışıyor.\n")
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(1, f"OMEGA: {exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
