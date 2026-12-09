import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/omega_source_index.py"


class ChecksumIndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        (self.root / "a.txt").write_bytes(b"hello\n")
        (self.root / "removed.txt").write_bytes(b"remove\n")
        (self.root / "unscoped.txt").write_bytes(b"out of scope\n")
        (self.root / "link").symlink_to("a.txt")
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True).strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def report(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--checksums", "--repo", str(self.root),
                               "--commit", self.git("rev-parse", "HEAD"), *args], capture_output=True, text=True)

    def test_exact_scope_ignores_worktree_and_reports_content_only_on_opt_in(self):
        (self.root / "a.txt").write_bytes(b"uncommitted")
        run = self.report("--include-path", "a.txt", "--hash-content")
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(len(report["files"]), 1)
        row = report["files"][0]
        self.assertEqual(row["content_sha256"], hashlib.sha256(b"hello\n").hexdigest())
        self.assertEqual(row["size_bytes"], 6)
        self.assertNotIn("a.txt", run.stdout)
        self.assertFalse(report["production_accepted"])
        metadata = json.loads(self.report("--include-path", "a.txt").stdout)
        self.assertFalse(metadata["file_contents_read"])
        self.assertIsNone(metadata["files"][0]["content_sha256"])

    def test_versioned_difference(self):
        (self.root / "a.txt").write_bytes(b"new")
        (self.root / "removed.txt").unlink()
        (self.root / "added.txt").write_bytes(b"add")
        self.commit()
        args = tuple(x for name in ("a.txt", "removed.txt", "added.txt")
                     for x in ("--include-path", name))
        run = self.report("--previous", self.base, *args)
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = json.loads(run.stdout)["files"]
        self.assertEqual({row["change"] for row in rows}, {"ADDED", "MODIFIED", "REMOVED"})
        self.assertEqual(run.stdout, self.report("--previous", self.base, "--include-path", "added.txt", "--include-path", "removed.txt", "--include-path", "a.txt").stdout)

    def test_mode_change_affects_metadata_without_changing_content(self):
        before = json.loads(self.report("--include-path", "a.txt", "--hash-content").stdout)
        (self.root / "a.txt").chmod(0o755)
        self.commit()
        after = json.loads(self.report("--include-path", "a.txt", "--hash-content", "--previous", self.base).stdout)
        old, new = before["files"][0], after["files"][0]
        self.assertEqual(new["change"], "MODIFIED")
        self.assertEqual(new["content_sha256"], old["content_sha256"])
        self.assertEqual(new["previous_metadata_sha256"], old["metadata_sha256"])
        self.assertNotEqual(new["metadata_sha256"], old["metadata_sha256"])

    def test_rejects_missing_scope_symlink_path_glob_and_traversal(self):
        for args in ((), ("--include-path", "link"), ("--include-path", "missing"),
                     ("--include-path", "*.txt"), ("--include-path", "../a.txt"),
                     ("--include-path", "a.txt", "--include-path", "a.txt")):
            with self.subTest(args=args):
                run = self.report(*args)
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(run.stdout, "")

    def test_modes_do_not_silently_ignore_checksum_flags(self):
        run = subprocess.run([sys.executable, str(SCRIPT), "--classify", "--repo", str(self.root),
                              "--commit", self.base, "--hash-content"], capture_output=True)
        self.assertEqual(run.returncode, 2)

    def test_oversized_blob_fails_closed_and_does_not_report_partial_results(self):
        (self.root / "large.bin").write_bytes(b"x" * 262145)
        self.commit()
        run = self.report("--include-path", "a.txt", "--include-path", "large.bin", "--hash-content")
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, "")
        self.assertIn("INDEX_LIMIT", run.stderr)
