"""Opt-in real PostgreSQL/Qdrant/E5 tests using disposable local fixtures."""
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

from backend.hybrid_embedding import DIMENSIONS, E5Embedding, MODEL_ID
from backend.postgres_hybrid_retrieval import (
    HybridRetrieval, QdrantVectors, RetrievalDenied, _local_config, _read_approved_file, _read_private_json,
    _vector, migrate,
)


def test_explicit_postgres_requires_numeric_loopback_and_no_extra_options():
    config = dict(host="127.0.0.1", port=5543, dbname="fixture", user="owner_app", password="synthetic")
    assert _local_config(config) == config
    for change in ({"host": "localhost"}, {"port": True}, {"password": ""}, {"hostaddr": "192.0.2.1"}):
        with pytest.raises(RetrievalDenied):
            _local_config(config | change)


def test_private_config_denies_duplicates_links_and_public_permissions(tmp_path):
    path = tmp_path / "pg.json"
    config = dict(host="127.0.0.1", port=5543, dbname="fixture", user="owner_app", password="synthetic")
    path.write_text(json.dumps(config))
    path.chmod(0o600)
    assert _read_private_json(path) == config
    alias = tmp_path / "alias.json"
    alias.symlink_to(path)
    with pytest.raises(RetrievalDenied):
        _read_private_json(alias)
    path.chmod(0o644)
    with pytest.raises(RetrievalDenied):
        _read_private_json(path)
    path.chmod(0o600)
    path.write_text('{"host":"127.0.0.1", "host":"127.0.0.1"}')
    with pytest.raises(RetrievalDenied):
        _read_private_json(path)


def test_document_snapshot_denies_links_and_requires_approved_digest(tmp_path):
    data = b"Approved synthetic text."
    path = tmp_path / "file.txt"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    assert _read_approved_file(tmp_path, path.name, digest) == data
    with pytest.raises(RetrievalDenied):
        _read_approved_file(tmp_path, path.name, "0" * 64)
    alias = tmp_path / "alias.txt"
    alias.symlink_to(path)
    with pytest.raises(RetrievalDenied):
        _read_approved_file(tmp_path, alias.name, digest)
    alias.unlink()
    os.link(path, alias)
    with pytest.raises(RetrievalDenied):
        _read_approved_file(tmp_path, alias.name, digest)


def test_embedding_requires_explicit_verified_regular_assets(tmp_path):
    with pytest.raises(RetrievalDenied, match="assets unavailable"):
        E5Embedding(tmp_path)


def test_nonfinite_and_boolean_vectors_rejected():
    class Stub:
        def embed(self, text, *, query):
            return [self.first] + [0.0] * (DIMENSIONS - 1)
    stub = Stub()
    for invalid in (True, float("nan"), 0):
        stub.first = invalid
        with pytest.raises(RetrievalDenied):
            _vector(stub, "text", query=False)
    stub.first = 1.0
    assert len(_vector(stub, "text", query=False)) == DIMENSIONS


def test_vector_service_has_no_proxy_redirect_or_plaintext_payload():
    client = QdrantVectors(6333)
    point = uuid4()
    with patch.object(client, "_request", return_value={"status": "completed"}) as send:
        client.upsert([(point, [1.0] + [0.0] * (DIMENSIONS - 1))])
    body = send.call_args.args[2]
    assert set(body["points"][0]) == {"id", "vector"}
    with pytest.raises(RetrievalDenied):
        QdrantVectors(6333, host="192.0.2.1")


@pytest.fixture(scope="module")
def live():
    path = os.environ.get("OMEGA_HYBRID_TEST_CONFIG")
    if not path:
        pytest.skip("explicit disposable local PostgreSQL, Qdrant and model fixtures required")
    import psycopg
    from psycopg import sql

    config = json.loads(Path(path).read_text())
    # This test fixture creates its least-privileged app role only in its disposable database.
    admin, runtime = config["admin"], config["runtime"]
    assert "hybrid_fixture" == admin["dbname"] == runtime["dbname"]
    assert runtime["user"] == "hybrid_fixture_app"
    with psycopg.connect(**admin) as db:
        db.execute(sql.SQL(
            "CREATE ROLE hybrid_fixture_app LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
        ).format(sql.Literal(runtime["password"])))
    migrate(admin, runtime["user"])
    vectors = QdrantVectors(config["qdrant_port"])
    vectors.prepare()
    embedding = E5Embedding(Path(config["model_dir"]))
    return HybridRetrieval(runtime, vectors, embedding), runtime


def scope(owner, level="internal"):
    return {"owner_id": owner * 64, "clearance": level}


def test_real_hybrid_search_acl_and_delete(live):
    app, runtime = live
    important = b"PostgreSQL row-level security separates the documents belonging to different owners."
    app.ingest("isolation.txt", important, access_level="public", **scope("a"))
    app.ingest("irrelevant.txt", b"A train can travel between Ankara and Istanbul.", access_level="public", **scope("a"))
    app.ingest("priv.txt", b"Internal notes: PostgreSQL permissions protect documents.", access_level="internal", **scope("a"))
    app.ingest("another.txt", important, access_level="public", **scope("b"))
    hits = app.search("What prevents access to another user's records?", **scope("a", "public"))
    assert hits[0]["path"] == "isolation.txt"
    turkish = app.search("Farklı müşterilerin kayıtlarının birbirine görünmesini ne engeller?", **scope("a", "public"))
    assert turkish[0]["path"] == "isolation.txt"
    assert {hit["path"] for hit in hits} == {"isolation.txt", "irrelevant.txt"}
    assert hits[0]["revision"] == hashlib.sha256(important).hexdigest()
    assert hits[0]["line"] == 1 and hits[0]["untrusted_content"]
    assert "priv.txt" in {hit["path"] for hit in app.search("PostgreSQL permissions", **scope("a"))}
    assert app.forget("priv.txt", **scope("a", "public"))["forgotten"] is False
    assert app.forget("isolation.txt", **scope("a")) == {"forgotten": True, "vector_cleanup_pending": False}
    assert "isolation.txt" not in {hit["path"] for hit in app.search("PostgreSQL security", **scope("a"))}
    assert [hit["path"] for hit in app.search("PostgreSQL security", **scope("b"))] == ["another.txt"]
    # Check that the actual runtime role obeys owner policy even without app predicates.
    import psycopg
    with psycopg.connect(**runtime) as db:
        assert db.execute("SELECT count(*) FROM omega_hybrid_v1.sources").fetchone() == (0,)
        db.execute("SELECT set_config('omega.owner_id',%s,true)", ("b"*64,))
        assert db.execute("SELECT path FROM omega_hybrid_v1.sources").fetchall() == [("another.txt",)]


def test_real_index_durable_pending_and_replacement(live):
    app, runtime = live
    initial = b"An old approved synthetic document."
    replacement = b"A confirmed new text about encrypted backups."
    app.ingest("replace.txt", initial, access_level="public", **scope("c"))
    with patch.object(app.vectors, "upsert", side_effect=RetrievalDenied("synthetic local vector outage")):
        with pytest.raises(RetrievalDenied, match="synthetic local vector outage"):
            app.ingest("replace.txt", replacement, access_level="public", **scope("c"))
    assert app.search("backup encryption", **scope("c")) == []
    receipt = app.ingest("replace.txt", replacement, access_level="public", **scope("c"))
    assert receipt["model"] == MODEL_ID
    assert receipt["vector_cleanup_pending"] is False
    hits = app.search("backup encryption", **scope("c"))
    assert hits[0]["revision"] == hashlib.sha256(replacement).hexdigest()
    with patch.object(app.vectors, "discard", side_effect=RetrievalDenied("synthetic local vector outage")):
        assert app.forget("replace.txt", **scope("c")) == {"forgotten": True, "vector_cleanup_pending": True}
    assert app.search("backup encryption", **scope("c")) == []
    assert app.forget("replace.txt", **scope("c")) == {"forgotten": False, "vector_cleanup_pending": False}


def test_real_unexpected_permissive_policy_rejected(live):
    import psycopg

    app, _ = live
    admin = json.loads(Path(os.environ["OMEGA_HYBRID_TEST_CONFIG"]).read_text())["admin"]
    with psycopg.connect(**admin) as db:
        db.execute("CREATE POLICY unexpected_public ON omega_hybrid_v1.sources USING (true)")
    try:
        with pytest.raises(RetrievalDenied, match="restricted PostgreSQL owner policy"):
            app.search("public documents", **scope("a"))
    finally:
        with psycopg.connect(**admin) as db:
            db.execute("DROP POLICY unexpected_public ON omega_hybrid_v1.sources")
