from pathlib import Path
import tempfile
import unittest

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
