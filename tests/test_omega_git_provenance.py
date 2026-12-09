import hashlib
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from backend.metadata import MetadataStore
from scripts.omega_git_provenance import record_git_snapshot

OWNER = "a" * 64
OTHER = "b" * 64
REPO_ID = "c" * 64
NOW = "2026-12-09T08:00:00Z"


class GitProvenanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")
        (self.repo / "private-path.txt").write_bytes(b"fixture bytes")
        (self.repo / "second.txt").write_bytes(b"second fixture")
        self.commit = self.save()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = MetadataStore(
            self.db, clock=lambda: datetime(2026, 12, 9, 8, tzinfo=timezone.utc)
        )

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def save(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def ingest(self, paths=("private-path.txt",), **kwargs):
        return record_git_snapshot(
            self.store, self.repo, kwargs.pop("commit", self.commit), paths, repo_id=REPO_ID,
            owner_id=kwargs.pop("owner_id", OWNER), access_level="confidential", retention_days=1,
            clock=lambda: datetime(2026, 12, 9, 8, tzinfo=timezone.utc), **kwargs)

    def read(self, source, **kwargs):
        return self.store.read_source(source, owner_id=kwargs.get("owner_id", OWNER),
                                      clearance=kwargs.get("clearance", "confidential"),
                                      as_of=kwargs.get("as_of", NOW))

    def test_scoped_provenance_from_committed_bytes(self):
        (self.repo / "private-path.txt").write_bytes(b"uncommitted")
        proof = self.ingest(hash_content=True)
        source, = proof["source_ids"]
        row = self.read(source)
        self.assertEqual(row["checksum_sha256"], hashlib.sha256(b"fixture bytes").hexdigest())
        self.assertEqual(row["verified_at"], NOW)
        self.assertEqual(row["retention_days"], 1)
        self.assertEqual(row["source_type"], "local")
        self.assertNotIn("private-path.txt", str(row))
        self.assertFalse(proof["production_accepted"])
        self.assertIsNone(self.read(source, owner_id=OTHER))
        self.assertIsNone(self.read(source, clearance="internal"))
        self.assertIsNone(self.read(source, as_of="2026-12-10T08:00:00Z"))

    def test_version_evidence_survives_close_and_reopen(self):
        db_path = self.repo / "restart.sqlite"
        self.db = sqlite3.connect(db_path)
        clock = lambda: datetime(2026, 12, 9, 8, tzinfo=timezone.utc)
        self.store = MetadataStore(self.db, clock=clock)
        source, = self.ingest()["source_ids"]
        self.db.close()
        self.db = sqlite3.connect(db_path)
        self.addCleanup(self.db.close)
        self.store = MetadataStore(self.db, clock=clock)
        row = self.read(source)
        self.assertEqual(row["git_version"]["commit"], self.commit)
        self.assertEqual(row["git_version"]["repo_id"], REPO_ID)
        self.assertEqual(row["git_version"]["path_sha256"], hashlib.sha256(b"private-path.txt").hexdigest())
        self.assertRegex(row["git_version"]["metadata_sha256"], r"^[0-9a-f]{64}$")
        self.assertNotIn("private-path.txt", str(row))
        self.assertIsNone(self.read(source, owner_id=OTHER))
        self.assertIsNone(self.read(source, as_of="2026-12-10T08:00:00Z"))

    def test_repeated_scope_does_not_replace_bound_version(self):
        source, = self.ingest()["source_ids"]
        self.assertEqual(self.read(source)["git_version"], self.read(self.ingest()["source_ids"][0])["git_version"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM provenance_git_versions").fetchone(), (1,))
        self.db.execute("UPDATE provenance_git_versions SET metadata_sha256=?", ("f" * 64,))
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "conflicting Git version"):
            self.ingest()

    def test_metadata_mode_and_new_commit(self):
        first = self.ingest()["source_ids"][0]
        self.assertNotIn("checksum_sha256", self.read(first))
        self.assertEqual(first, self.ingest()["source_ids"][0])
        (self.repo / "private-path.txt").write_bytes(b"changed")
        second = self.ingest(commit=self.save())["source_ids"][0]
        self.assertNotEqual(first, second)
        self.assertNotEqual(first, self.ingest(owner_id=OTHER)["source_ids"][0])

    def test_missing_path_does_not_partially_record(self):
        with self.assertRaisesRegex(ValueError, "CHECKSUM_PATH_UNAVAILABLE"):
            self.ingest(("private-path.txt", "not-allowed.txt"))
        self.assertEqual(self.db.execute("select count(*) from provenance").fetchone(), (0,))

    def test_failed_batch_rolls_back_preceding_rows(self):
        self.db.execute("""CREATE TRIGGER test_deny_second BEFORE INSERT ON provenance
            WHEN (SELECT count(*) FROM provenance) >= 1 BEGIN
            SELECT RAISE(ABORT, 'test denied'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test denied"):
            self.ingest(("private-path.txt", "second.txt"), hash_content=True)
        self.assertEqual(self.db.execute("select count(*) from provenance").fetchone(), (0,))
        self.assertEqual(self.db.execute("select count(*) from provenance_checksums").fetchone(), (0,))
