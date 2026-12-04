"""Hybrid search exercises the actual index with synthetic fixture vectors."""

import hashlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.hybrid_retrieval import search
from backend.retrieval import LocalRetrieval, RetrievalDenied

OWNER = "a" * 64
OTHER = "b" * 64
QUERY = "kurulum"
ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(value).hexdigest()


def ingest(index, name, text, *, owner=OWNER, access="public", retention=30):
    data = text.encode()
    revision = index.ingest(name, data, owner_id=owner, access_level=access, retention_days=retention)
    return {"id": name, "path": name, "line": 1, "revision": revision, "text_sha256": digest(data)}


def approved_files(root, pairs, *, query=QUERY, owner=OWNER, clearance="public"):
    vector_path = root / "vectors.json"
    bundle = {
        "schema": "omega.vector-bundle.v1",
        "model": {"id": "synthetic/fixture", "revision": "e" * 40, "dimension": 2, "normalization": "l2"},
        "documents": [{"id": row["id"], "vector": vector} for row, vector in pairs],
        "query": {"vector": [1, 0]},
    }
    vector_path.write_text(json.dumps(bundle), encoding="utf-8")
    scope_path = root / "scope.json"
    scope = {
        "schema": "omega.hybrid-scope.v1", "query_sha256": digest(query.encode()),
        "vector_bundle_sha256": digest(vector_path.read_bytes()), "owner_id": owner, "clearance": clearance,
        "documents": [row for row, _ in pairs],
    }
    scope_path.write_text(json.dumps(scope), encoding="utf-8")
    return {"scope_path": scope_path, "scope_sha256": digest(scope_path.read_bytes()), "vector_path": vector_path}


@pytest.fixture
def index():
    with sqlite3.connect(":memory:") as db:
        yield LocalRetrieval(db)
    db.close()


def test_hybrid_fuses_rankings_and_keeps_both_channels_in_scope(index, tmp_path):
    lexical = ingest(index, "tr.txt", "Türkçe kurulum rehberi")
    translated = ingest(index, "en.txt", "English installation guide")
    ingest(index, "outside.txt", "kurulum kurulum kurulum")
    paths = approved_files(tmp_path, [(lexical, [.6, .8]), (translated, [1, 0])])
    hits = search(index, QUERY, owner_id=OWNER, clearance="public", **paths)["results"]
    assert [hit["path"] for hit in hits] == ["tr.txt", "en.txt"]
    assert hits[0]["ranking"]["bm25"] == 1
    assert hits[0]["ranking"]["semantic"] == 2
    assert hits[1]["ranking"]["bm25"] is None
    assert hits[1]["ranking"]["semantic"] == 1
    assert hits[1]["ranking"]["cosine"] == 1
    assert hits[1]["untrusted_content"] is True


def test_other_owner_expired_private_and_stale_rows_do_not_affect_rank(tmp_path):
    now = [datetime(2026, 12, 4, tzinfo=timezone.utc)]
    with sqlite3.connect(":memory:") as db:
        index = LocalRetrieval(db, clock=lambda: now[0])
        expired = ingest(index, "expired.txt", "kurulum geçmiş bilgi", retention=1)
        foreign = ingest(index, "foreign.txt", "kurulum başka sahip", owner=OTHER)
        private = ingest(index, "private.txt", "kurulum sınırlı bilgi", access="internal")
        stale = ingest(index, "stale.txt", "kurulum eski sürüm")
        now[0] += timedelta(days=2)
        ingest(index, "stale.txt", "kurulum yeni sürüm")
        local = ingest(index, "valid.txt", "kurulum herkese açık")
        paths = approved_files(tmp_path, [(local, [.6, .8]), *(
            (excluded, [1, 0]) for excluded in (expired, foreign, private, stale)
        )])
        hits = search(index, QUERY, owner_id=OWNER, clearance="public", **paths)["results"]
    db.close()
    assert [hit["path"] for hit in hits] == ["valid.txt"]
    assert hits[0]["ranking"]["bm25"] == hits[0]["ranking"]["semantic"] == 1


def test_bundle_and_query_and_actor_are_bound_to_operator_approval(index, tmp_path):
    row = ingest(index, "source.txt", "kurulum deneme")
    paths = approved_files(tmp_path, [(row, [1, 0])])
    with pytest.raises(RetrievalDenied, match="query checksum"):
        search(index, "different query", owner_id=OWNER, clearance="public", **paths)
    with pytest.raises(RetrievalDenied, match="operator selection"):
        search(index, QUERY, owner_id=OWNER, clearance="internal", **paths)
    paths["vector_path"].write_text("{}")
    with pytest.raises(RetrievalDenied, match="checksum mismatch"):
        search(index, QUERY, owner_id=OWNER, clearance="public", **paths)


@pytest.mark.parametrize("invalid", [[True, 0], [.2, .2], [float("nan"), 0], [1], [float("inf"), 0]])
def test_invalid_vector_is_rejected_before_ranking(index, tmp_path, invalid):
    row = ingest(index, "source.txt", "kurulum deneme")
    paths = approved_files(tmp_path, [(row, invalid)])
    with pytest.raises(RetrievalDenied, match="embedding"):
        search(index, QUERY, owner_id=OWNER, clearance="public", **paths)


def test_approved_citation_text_must_match_current_row(index, tmp_path):
    row = ingest(index, "source.txt", "kurulum deneme")
    row["text_sha256"] = digest(b"different citation")
    paths = approved_files(tmp_path, [(row, [1, 0])])
    with pytest.raises(RetrievalDenied, match="citation text checksum"):
        search(index, QUERY, owner_id=OWNER, clearance="public", **paths)


def test_packaged_cli_searches_read_only(tmp_path):
    tmp_path.chmod(0o700)
    db_path = tmp_path / "index.sqlite"
    with sqlite3.connect(db_path) as db:
        row = ingest(LocalRetrieval(db), "source.txt", "installation guide")
    db.close()
    db_path.chmod(0o600)
    before = digest(db_path.read_bytes())
    paths = approved_files(tmp_path, [(row, [1, 0])])
    args = [
        sys.executable, "-m", "backend.hybrid_retrieval", "--db", str(db_path), "--owner-id", OWNER,
        "--clearance", "public", "--scope", str(paths["scope_path"]), "--scope-sha256",
        paths["scope_sha256"], "--vectors", str(paths["vector_path"]), QUERY,
    ]
    completed = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=8, check=True)
    hit, = json.loads(completed.stdout)["results"]
    assert hit["revision"] == row["revision"] and hit["ranking"]["bm25"] is None
    assert digest(db_path.read_bytes()) == before
