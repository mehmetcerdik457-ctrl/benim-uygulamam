from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

from scripts.omega_review_matrix import build, EvidenceError
from scripts.omega_acceptance_gate import EXPECTED, _load_catalog

ROOT = Path(__file__).resolve().parents[1]


class ReviewMatrixTests(unittest.TestCase):
    def test_100_ids_and_no_promotions(self):
        out = build(ROOT)
        self.assertEqual([r["id"] for r in out["rows"]], list(EXPECTED))
        self.assertEqual({r["production_status"] for r in out["rows"]}, {"BLOCKED"})
        self.assertEqual(out["production_accepted_count"],0)
        self.assertNotEqual(out["scope"]["extra_roadmap"], out["scope"]["connectors"])

    def test_exact_commit_never_reads_review_inputs_from_worktree(self):
        head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
        with patch("scripts.omega_review_matrix._bounded_json_file",
                   side_effect=AssertionError("worktree JSON read")):
            out = build(ROOT, checkpoint_commit=head)
        self.assertEqual(out["inventory_inputs"], "COMMITTED_GIT")
        self.assertEqual(out["checkpoint_snapshot"], head)
        self.assertEqual(out["production_accepted_count"], 0)

    def test_historical_duplicate_or_wrong_fingerprint_denied(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder)/"historical.csv"
            header = "id,description_sha256,production_acceptance\n"
            fingerprint = _load_catalog()["OMEGA-001"]["description_sha256"]
            for raw in (header + "OMEGA-001,wrong,BLOCKED\n",
                        header + f"OMEGA-001,{fingerprint},BLOCKED\n"*2):
                f.write_text(raw,encoding="utf-8")
                with self.assertRaisesRegex(EvidenceError,"historical CSV"):
                    build(ROOT,f)


class CheckpointTests(unittest.TestCase):
    def test_exact_git_evidence_is_engineering_only(self):
        from scripts.omega_review_matrix import checkpoint_rows
        from scripts.omega_source_index import GitSnapshot
        snap = GitSnapshot(ROOT)
        head = "0dbdda643536b6c613a25b272e36a632553987ec"
        row = dict(id="OMEGA-002", requirement_sha256=_load_catalog()["OMEGA-002"]["description_sha256"],
                   commit=head, ci_run_id=48256504293, paths=["local-model/runtime-profile.mjs"])
        result = checkpoint_rows(snap, head, {"schema": "omega.engineering-checkpoints.v1", "rows": [row]})
        self.assertEqual(result["OMEGA-002"]["source_match"], "SAME_TRACKED_BLOBS")
        self.assertNotIn("production_status", result["OMEGA-002"])
        self.assertEqual(result["OMEGA-002"]["ci_record"], "RECORDED_NOT_REQUERIED")

    def test_wrong_fingerprint_missing_path_nonancestor_and_duplicates_rejected(self):
        from scripts.omega_review_matrix import checkpoint_rows
        from scripts.omega_source_index import GitSnapshot
        snap = GitSnapshot(ROOT)
        head = "0dbdda643536b6c613a25b272e36a632553987ec"
        row = dict(id="OMEGA-002", requirement_sha256=_load_catalog()["OMEGA-002"]["description_sha256"],
                   commit=head, ci_run_id=48256504293, paths=["local-model/runtime-profile.mjs"])
        for rows in ([dict(row, requirement_sha256="wrong")], [dict(row, paths=["missing.py"])],
                     [dict(row, commit="0"*40)], [row,row], [dict(row, production_status="ACCEPTED")]):
            with self.subTest(rows=rows), self.assertRaises(EvidenceError):
                checkpoint_rows(snap, head, {"schema": "omega.engineering-checkpoints.v1", "rows": rows})

    def test_same_blob_with_different_file_mode_is_not_matching(self):
        from scripts.omega_review_matrix import checkpoint_rows
        from scripts.omega_source_index import GitSnapshot
        class ChangedSnapshot(GitSnapshot):
            def tree(self, commit, **kwargs):
                out = super().tree(commit, **kwargs)
                if commit == "0dbdda643536b6c613a25b272e36a632553987ec":
                    historical = super().tree("6c4e78ce81438b553fb174dc4cded76648f17b36", **kwargs)
                    oid, mode = historical[b"scripts/omega_source_index.py"]
                    out[b"scripts/omega_source_index.py"] = (oid, "100644" if mode == "100755" else "100755")
                return out
        snap = ChangedSnapshot(ROOT)
        row = dict(id="OMEGA-015", requirement_sha256=_load_catalog()["OMEGA-015"]["description_sha256"],
                   commit="6c4e78ce81438b553fb174dc4cded76648f17b36",
                   ci_run_id=48246520465, paths=["scripts/omega_source_index.py"])
        result = checkpoint_rows(snap, "0dbdda643536b6c613a25b272e36a632553987ec",
                                 {"schema": "omega.engineering-checkpoints.v1", "rows": [row]})
        self.assertEqual(result["OMEGA-015"]["source_match"], "HISTORICAL_ONLY_SOURCE_CHANGED")
