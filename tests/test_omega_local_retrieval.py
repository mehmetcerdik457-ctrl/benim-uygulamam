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
CHAT_HEADER = b'{"schema":"omega.chat-export.v1"}\n'
CHAT_TIME = "2026-11-28T16:52:00Z"


def chat_line(text, role="user"):
    return json.dumps(dict(role=role, timestamp=CHAT_TIME, text=text)).encode("utf-8") + b"\n"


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


def test_approved_chat_citation_preserves_physical_line_and_metadata(store):
    index, _ = store
    data = CHAT_HEADER + chat_line("Bir soru") + chat_line("Çevrimiçi rehber\nYardım", role="assistant")
    with pytest.raises(RetrievalDenied):
        index.ingest("chat.jsonl", data, owner_id=OWNER, access_level="internal")
    index.ingest("chat.jsonl", data, owner_id=OWNER, access_level="internal", document_format="chat-jsonl")
    assert index.search("ÇEVRİMİÇİ", owner_id=OWNER, clearance="public") == []
    assert index.search("assistant", owner_id=OWNER, clearance="internal") == []
    assert index.search("ÇEVRİMİÇİ", owner_id=OWNER, clearance="internal") == [{
        "path": "chat.jsonl", "line": 3, "text": "Çevrimiçi rehber\nYardım",
        "revision": hashlib.sha256(data).hexdigest(), "verified_at": "2026-12-03T12:00:00Z",
        "untrusted_content": True, "chat": {"role": "assistant", "timestamp": CHAT_TIME},
    }]
    assert index.forget("chat.jsonl", owner_id=OWNER, clearance="internal")
    assert index.search("rehber", owner_id=OWNER, clearance="internal") == []


@pytest.mark.parametrize("invalid", [
    b'{"schema":"omega.chat-export.v2"}\n' + chat_line("unknown schema"),
    CHAT_HEADER,
    CHAT_HEADER + b"\n" + chat_line("blank source line"),
    CHAT_HEADER + b'{"role":"user","role":"assistant","timestamp":"2026-11-28T16:52:00Z","text":"duplicate"}\n',
    CHAT_HEADER + chat_line("invalid role", role="tool"),
    CHAT_HEADER + chat_line("bad timestamp").replace(b"11-28", b"11-31"),
    CHAT_HEADER + chat_line("invalid encoding").replace(b"invalid encoding", rb"\ud800"),
    CHAT_HEADER + chat_line("valid earlier message") + rb'{"role":"user","timestamp":"2026-11-28T16:52:00Z","text":"pa\u0073sword = synthetic"}',
])
def test_malformed_or_sensitive_chat_does_not_persist_any_message(store, invalid):
    index, _ = store
    with pytest.raises(RetrievalDenied):
        index.ingest("chat.jsonl", invalid, owner_id=OWNER, access_level="public", document_format="chat-jsonl")
    assert index.db.execute("SELECT COUNT(*) FROM knowledge_lines").fetchone() == (0,)
    assert index.db.execute("SELECT COUNT(*) FROM provenance").fetchone() == (0,)


def test_chat_replacement_rolls_back_when_token_insert_fails(store):
    index, _ = store
    scope = {"owner_id": OWNER, "access_level": "public", "document_format": "chat-jsonl"}
    revision = index.ingest("chat.jsonl", CHAT_HEADER + chat_line("previous message"), **scope)
    index.db.executescript("""
        CREATE TRIGGER fail_new_token BEFORE INSERT ON knowledge_tokens
        WHEN new.term='rejected' BEGIN SELECT RAISE(ABORT, 'synthetic write failure'); END;
    """)
    with pytest.raises(sqlite3.IntegrityError, match="synthetic write failure"):
        index.ingest("chat.jsonl", CHAT_HEADER + chat_line("rejected replacement"), **scope)
    assert index.search("previous", owner_id=OWNER, clearance="public")[0]["revision"] == revision
    assert index.search("replacement", owner_id=OWNER, clearance="public") == []
    assert index.db.execute("SELECT COUNT(*) FROM provenance").fetchone() == (1,)


def test_chat_message_and_plain_line_rank_without_metadata_terms(store):
    index, _ = store
    index.ingest("z.txt", b"alpha beta", owner_id=OWNER, access_level="public")
    index.ingest("a.jsonl", CHAT_HEADER + chat_line("alpha beta"), owner_id=OWNER,
                 access_level="public", document_format="chat-jsonl")
    results = index.search("beta", owner_id=OWNER, clearance="public")
    assert [(row["path"], row["line"]) for row in results] == [("a.jsonl", 2), ("z.txt", 1)]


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


def test_cli_requires_approved_hash_and_chat_format(tmp_path):
    path = tmp_path / "sample.jsonl"
    data = CHAT_HEADER + chat_line("final fixture")
    path.write_bytes(data)
    args = [sys.executable, "-m", "backend.retrieval", "--db", str(tmp_path / "chat.sqlite"),
            "--owner-id", OWNER, "--clearance", "internal"]
    ingest = [*args, "ingest", "--root", str(tmp_path), "--path", path.name, "--access-level", "internal"]
    checksum = hashlib.sha256(data).hexdigest()
    unsupported = subprocess.run([*ingest, "--sha256", checksum], capture_output=True, text=True)
    unapproved = subprocess.run([*ingest, "--format", "chat-jsonl", "--sha256", OWNER], capture_output=True, text=True)
    assert unsupported.returncode == unapproved.returncode == 2
    assert "checksum mismatch" in unapproved.stderr
    subprocess.run([*ingest, "--format", "chat-jsonl", "--sha256", checksum], check=True, capture_output=True)
    query = subprocess.run([*args, "search", "fixture"], check=True, capture_output=True, text=True)
    result = json.loads(query.stdout)["results"][0]
    assert result["revision"] == checksum and result["line"] == 2
    assert result["chat"] == {"role": "user", "timestamp": CHAT_TIME}
