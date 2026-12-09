"""Offline operator console for the V34 approval-gated integrity queue."""

import argparse
import fcntl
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
sys.path.insert(0, str(ROOT))
from omega_runtime.runtime_source import verified_runtime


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
    runtime = verified_runtime(ROOT)
    sys.path.insert(0, str(runtime))
    from omega_runtime.lanes import Lane, LaneCoordinator
    return Lane, LaneCoordinator


def _bounded_input(path, size_limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("Düzenli izin dosyası gerekli")
        data = f.read(size_limit + 1)
        if len(data) > size_limit:
            raise ValueError("İzin girdisi boyut sınırını aştı")
    return data


def _unique_json(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Yinelenen JSON alanı")
    return value


def _hex(value, size):
    if not isinstance(value, str) or not re.fullmatch(f"[a-f0-9]{{{size*2}}}",value):
        raise ValueError("Geçersiz açık anahtar veya imza biçimi")
    return bytes.fromhex(value)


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
        if args.action == "configure-signed":
            return coordinator.configure_signed(owner,
                _hex(_bounded_input(args.owner_public_hex,128).decode("ascii").strip(),32),
                _hex(_bounded_input(args.auditor_public_hex,128).decode("ascii").strip(),32))
        if args.action == "signed-run":
            envelope = json.loads(_bounded_input(args.permit,8192),object_pairs_hook=_unique_json)
            if type(envelope) is not dict or envelope.keys() != {"permit","signatures"} or type(envelope["signatures"]) is not dict:
                raise ValueError("İmzalı izin zarfı geçersiz")
            signatures = {role:_hex(data,64) for role,data in envelope["signatures"].items()}
            return coordinator.run_signed(owner,envelope["permit"],signatures)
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
    setup = commands.add_parser("configure-signed", help="Boş kuyrukta iki bağımsız Ed25519 açık anahtarı kaydet")
    setup.add_argument("--owner-public-hex", required=True, type=Path)
    setup.add_argument("--auditor-public-hex", required=True, type=Path)
    signed = commands.add_parser("signed-run", help="Yalnız imzalı izinle belirtilen yerel SHA-256 görevini çalıştır")
    signed.add_argument("--permit", required=True, type=Path)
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
