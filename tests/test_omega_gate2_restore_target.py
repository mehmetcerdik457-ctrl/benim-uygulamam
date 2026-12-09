import copy
import unittest
from scripts.omega_gate2_restore_target import check

def sample():
    return {"project": "demo", "production_branch": "br-prod", "target": {"branch": "br-staging", "database": "omega_restore_check"},
            "branches": [{"id": "br-prod", "project_id": "demo", "default": True},
                         {"id": "br-staging", "project_id": "demo", "default": False, "primary": False,
                          "protected": False, "current_state": "ready", "init_source": "schema-only"}]}

class GuardTests(unittest.TestCase):
    def test_candidate_only(self): self.assertEqual(check(sample()), [])
    def test_no_target(self):
        s = sample(); del s["target"]; self.assertIn("NO_DESIGNATED_ISOLATED_TARGET", check(s))
    def test_main_forbidden(self):
        s = sample(); s["target"]["branch"] = "br-prod"; self.assertIn("INVALID_OR_PRODUCTION_TARGET", check(s))
    def test_neondb_forbidden(self):
        s = sample(); s["target"]["database"] = "neondb"; self.assertIn("DEDICATED_DATABASE_REQUIRED", check(s))
    def test_parent_data_forbidden(self):
        s = sample(); s["branches"][1]["init_source"] = "parent-data"; self.assertIn("PARENT_DATA_INHERITED", check(s))
    def test_duplicate_forbidden(self):
        s = sample(); s["branches"].append(copy.deepcopy(s["branches"][1])); self.assertIn("BRANCH_NOT_UNIQUE_IN_INVENTORY", check(s))
    def test_wrong_project(self):
        s = sample(); s["branches"][1]["project_id"] = "other"; self.assertIn("BRANCH_NOT_PROVABLY_NONPRODUCTION", check(s))
    def test_missing_origin(self):
        s = sample(); del s["branches"][1]["init_source"]; self.assertIn("BRANCH_ORIGIN_NOT_VERIFIED", check(s))
    def test_missing_production(self):
        s = sample(); s["branches"].pop(0); self.assertIn("UNKNOWN_PRODUCTION_BOUNDARY", check(s))
    def test_archived_target(self):
        s = sample(); s["branches"][1]["current_state"] = "archived"; self.assertIn("BRANCH_NOT_READY", check(s))
    def test_unknown_protection(self):
        s = sample(); del s["branches"][1]["protected"]; self.assertIn("BRANCH_NOT_PROVABLY_NONPRODUCTION", check(s))
