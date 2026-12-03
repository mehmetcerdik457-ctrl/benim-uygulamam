import hashlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from backend.retrieval import LocalRetrieval, RetrievalDenied, read_authorized_document

OWNER = "a" * 64
OTHER = "b" * 64


@pytest.fixture
def store():
    clock = [datetime(2026, 12, 3, 12, tzinfo=timezone.utc)]
    with sqlite3.connect(":memory:") as db:
        yield LocalRetrieval(db, clock=lambda: clock[0]), clock


def test_scope_update_search_citation_and_forget(store):
    index, _ = store
    text = "# Kurulum\nTürkçe kurulum rehberi\nÇevrimdışı adımlar"
    first = index.ingest("docs/guide.md", text.encode(), owner_id=OWNER, access_level="internal")
    assert index.search("TÜRKÇE kurulum", owner_id=OWNER, clearance="public") == []
    assert index.search("kurulum", owner_id=OTHER, clearance="internal") == []
    results = index.search("TÜRKÇE kurulum", owner_id=OWNER, clearance="internal")
    assert results == [{
        "path": "docs/guide.md", "line": 2, "text": "Türkçe kurulum rehberi",
        "revision": hashlib.sha256(text.encode()).hexdigest(),
        "verified_at": "2026-12-03T12:00:00Z", "untrusted_content": True,
    }]
    second = index.ingest("docs/guide.md", b"New manual", owner_id=OWNER, access_level="internal")
    assert second != first
    assert index.search("kurulum", owner_id=OWNER, clearance="internal") == []
    assert index.search("manual", owner_id=OWNER, clearance="internal")[0]["revision"] == second
    assert index.forget("docs/guide.md", owner_id=OTHER, clearance="internal") is False
    assert index.forget("docs/guide.md", owner_id=OWNER, clearance="public") is False
    assert index.forget("docs/guide.md", owner_id=OWNER, clearance="internal") is True
    assert index.search("manual", owner_id=OWNER, clearance="internal") == []
    assert index.db.execute("SELECT COUNT(*) FROM knowledge_tokens").fetchone() == (0,)


def test_retention_and_scope_are_applied_before_limit(store):
    index, clock = store
    for path, owner, access in [
        ("a.txt", OTHER, "public"), ("b.txt", OWNER, "internal"), ("c.txt", OWNER, "public"),
    ]:
        index.ingest(path, b"alpha beta", owner_id=owner, access_level=access, retention_days=1)
    assert [result["path"] for result in index.search("alpha", owner_id=OWNER, clearance="public", limit=1)] == ["c.txt"]
    clock[0] += timedelta(days=1)
    assert index.search("alpha", owner_id=OWNER, clearance="internal") == []


def test_bm25_ranks_turkish_term_frequency_and_line_length(store):
    index, _ = store
    snippets = {
        "a.txt": "çevrimiçi rehber arşiv dizin",
        "b.txt": "çevrimiçi rehber arşiv",
        "z.txt": "çevrimiçi rehber çevrimiçi",
    }
    for path, text in snippets.items():
        index.ingest(path, text.encode(), owner_id=OWNER, access_level="public")
    search = {"owner_id": OWNER, "clearance": "public"}
    assert [row["path"] for row in index.search("ÇEVRİMİÇİ REHBER", **search)] == ["z.txt", "b.txt", "a.txt"]
    assert index.search("rehber çevrimiçi", limit=1, **search)[0]["path"] == "z.txt"


@pytest.mark.parametrize("hidden", ["owner", "clearance", "expired", "future"])
def test_bm25_scope_excludes_hidden_lines_from_corpus_statistics(store, hidden):
    index, clock = store
    now = clock[0]
    owner = OTHER if hidden == "owner" else OWNER
    access = "internal" if hidden == "clearance" else "public"
    if hidden == "expired":
        clock[0] -= timedelta(days=1)
    if hidden == "future":
        clock[0] += timedelta(seconds=1)
    index.ingest("hidden.txt", b"alpha\n" * 8, owner_id=owner, access_level=access, retention_days=1)
    clock[0] = now
    index.ingest("z.txt", b"alpha beta beta", owner_id=OWNER, access_level="public")
    index.ingest("a.txt", b"alpha alpha beta\nalpha alpha beta", owner_id=OWNER, access_level="public")
    search = {"owner_id": OWNER, "clearance": "public"}

    # Both query terms occur in equally many accessible lines, and the matching
    # lines have the same length and frequency pattern in reverse order.
    rows = index.search("alpha beta", **search)
    assert [(row["path"], row["line"]) for row in rows] == [("a.txt", 1), ("a.txt", 2), ("z.txt", 1)]
    assert index.search("BETA ALPHA", **search) == rows

    # Now alpha actually is more common in the accessible corpus. Its lower
    # inverse document frequency should reverse the order of the two paths.
    index.ingest("visible.txt", b"alpha\n" * 8, owner_id=OWNER, access_level="public")
    assert [row["path"] for row in index.search("alpha beta", **search)] == ["z.txt", "a.txt", "a.txt"]


def test_bm25_average_length_excludes_disallowed_lines(store):
    index, _ = store
    index.ingest("a.txt", b"alpha", owner_id=OWNER, access_level="public")
    index.ingest("z.txt", b"alpha alpha beta beta gamma delta", owner_id=OWNER, access_level="public")
    filler = b"filler " * 60
    index.ingest("hidden.txt", filler, owner_id=OWNER, access_level="internal")
    search = {"owner_id": OWNER, "clearance": "public"}
    assert [row["path"] for row in index.search("alpha", **search)] == ["a.txt", "z.txt"]
    index.ingest("visible.txt", filler, owner_id=OWNER, access_level="public")
    assert [row["path"] for row in index.search("alpha", **search)] == ["z.txt", "a.txt"]


@pytest.mark.parametrize(("path", "body"), [
    ("unsafe.txt", b"password = fixture-value"),
    ("escaped.json", rb'{"pa\u0073sword": "fixture-value"}'),
    ("invalid.json", b"{missing"),
    ("oversized.txt", b"a" * (128 * 1024 + 1)),
    ("invalid.txt", b"\x00"),
    ("private.md", b"-----BEGIN " + b"PRIVATE KEY-----"),
])
def test_invalid_or_sensitive_sources_are_never_indexed(store, path, body):
    index, _ = store
    with pytest.raises(RetrievalDenied):
        index.ingest(path, body, owner_id=OWNER, access_level="public")
    assert index.db.execute("SELECT COUNT(*) FROM knowledge_documents").fetchone() == (0,)
    assert index.db.execute("SELECT COUNT(*) FROM provenance").fetchone() == (0,)


def test_rejected_replace_preserves_earlier_revision(store):
    index, _ = store
    index.ingest("a.txt", b"allowed source", owner_id=OWNER, access_level="internal")
    with pytest.raises(RetrievalDenied):
        index.ingest("a.txt", b"changed source", owner_id=OWNER, access_level="public")
    assert index.search("changed", owner_id=OWNER, clearance="internal") == []
    assert index.search("allowed", owner_id=OWNER, clearance="internal")[0]["path"] == "a.txt"


def test_file_reader_checks_expected_digest_and_does_not_follow_symlinks(tmp_path):
    good = tmp_path / "good.txt"
    good.write_bytes(b"alpha")
    link = tmp_path / "link.txt"
    link.symlink_to(good)
    checksum = hashlib.sha256(b"alpha").hexdigest()
    assert read_authorized_document(tmp_path, "good.txt", checksum) == b"alpha"
    for path, digest in [("good.txt", OWNER), ("link.txt", checksum), ("../good.txt", checksum)]:
        with pytest.raises(RetrievalDenied):
            read_authorized_document(tmp_path, path, digest)


def test_cli_local_roundtrip(tmp_path):
    path = tmp_path / "hello.json"
    data = b'{"topic":"alpha beta"}'
    path.write_bytes(data)
    args = [sys.executable, "-m", "backend.retrieval", "--db", str(tmp_path / "private.sqlite"),
            "--owner-id", OWNER, "--clearance", "internal"]
    missing = subprocess.run([*args, "search", "alpha"], capture_output=True, text=True)
    assert missing.returncode == 2
    assert not (tmp_path / "private.sqlite").exists()
    ingest = subprocess.run([*args, "ingest", "--root", str(tmp_path), "--path", path.name,
                             "--sha256", hashlib.sha256(data).hexdigest(), "--access-level", "internal"],
                            check=True, capture_output=True, text=True)
    assert len(json.loads(ingest.stdout)["revision"]) == 64
    query = subprocess.run([*args, "search", "alpha beta"], check=True, capture_output=True, text=True)
    assert json.loads(query.stdout)["results"][0]["path"] == path.name
    subprocess.run([*args, "forget", path.name], check=True, capture_output=True)
    query = subprocess.run([*args, "search", "alpha"], check=True, capture_output=True, text=True)
    assert json.loads(query.stdout)["results"] == []
    assert (tmp_path / "private.sqlite").stat().st_mode & 0o077 == 0
