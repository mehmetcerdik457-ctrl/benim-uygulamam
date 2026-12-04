"""Capture the exact bytes to validate and use for a local PostgreSQL restore."""

import argparse
import hashlib
import hmac
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path


MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
BLOCK_BYTES = 1024 * 1024


class ArchiveError(ValueError):
    pass


def _fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _regular_file(path):
    # NONBLOCK prevents a replaced file from hanging restore as a FIFO.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError("Normal bir arşiv dosyası gerekli.")
        if not 0 < info.st_size <= MAX_ARCHIVE_BYTES:
            raise ArchiveError("Arşiv 1 GiB sınırını aşıyor veya boş.")
        yield stream, info


def _copy_and_hash(source, target):
    size = 0
    digest = hashlib.sha256()
    while block := source.read(BLOCK_BYTES):
        size += len(block)
        if size > MAX_ARCHIVE_BYTES:
            raise ArchiveError("Arşiv 1 GiB sınırını aşıyor.")
        target.write(block)
        digest.update(block)
    if size == 0:
        raise ArchiveError("Arşiv boş.")
    return size, digest.hexdigest()


def snapshot(source_path, destination, expected_digest):
    with _regular_file(source_path) as (source, before):
        # The caller supplies a new filename in a private temporary directory.
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as target:
                size, digest = _copy_and_hash(source, target)
                after = os.fstat(source.fileno())
                named = os.stat(source_path, follow_symlinks=False)
                if (
                    size != before.st_size
                    or _fingerprint(before) != _fingerprint(after)
                    or _fingerprint(before) != _fingerprint(named)
                ):
                    raise ArchiveError("Arşiv okunurken değişti.")
                if not hmac.compare_digest(digest, expected_digest):
                    raise ArchiveError("Arşivin SHA-256 değeri beklenen kayıtla eşleşmiyor.")
        except BaseException:
            destination.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture")
    capture.add_argument("source", type=Path)
    capture.add_argument("destination", type=Path)
    capture.add_argument("expected_digest")
    commands.add_parser("stream")
    args = parser.parse_args()
    try:
        if args.command == "capture":
            snapshot(args.source, args.destination, args.expected_digest)
        else:
            _copy_and_hash(sys.stdin.buffer, sys.stdout.buffer)
    except ArchiveError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError:
        print("Arşiv dosyası güvenli biçimde okunamadı veya yazılamadı.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
