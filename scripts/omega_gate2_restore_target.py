#!/usr/bin/env python3
"""Offline GATE2 target selection; never connects or authorizes a restore."""
import argparse
import json
import re
from pathlib import Path

def check(snapshot):
    reasons = []
    project = snapshot.get("project")
    production = snapshot.get("production_branch")
    target = snapshot.get("target")
    branches = snapshot.get("branches")
    if not isinstance(branches, list) or any(not isinstance(b, dict) for b in branches):
        return ["INVALID_BRANCH_INVENTORY"]
    if not isinstance(project, str) or not project or not isinstance(production, str) or not re.fullmatch(r"br-[a-z0-9-]+", production):
        return ["UNKNOWN_PRODUCTION_BOUNDARY"]
    if sum(b.get("id") == production and b.get("project_id") == project and b.get("default") is True for b in branches) != 1:
        return ["UNKNOWN_PRODUCTION_BOUNDARY"]
    if not isinstance(target, dict):
        return ["NO_DESIGNATED_ISOLATED_TARGET"]
    branch_id = target.get("branch")
    if not isinstance(branch_id, str) or not re.fullmatch(r"br-[a-z0-9-]+", branch_id) or branch_id == production:
        return ["INVALID_OR_PRODUCTION_TARGET"]
    database = target.get("database")
    if not isinstance(database, str) or not re.fullmatch(r"omega_restore_[a-z0-9_]{1,40}", database):
        reasons.append("DEDICATED_DATABASE_REQUIRED")
    matches = [b for b in branches if b.get("id") == branch_id]
    if len(matches) != 1:
        return reasons + ["BRANCH_NOT_UNIQUE_IN_INVENTORY"]
    branch = matches[0]
    if branch.get("project_id") != project or any(branch.get(k) is not False for k in ("default", "primary", "protected")):
        reasons.append("BRANCH_NOT_PROVABLY_NONPRODUCTION")
    if branch.get("current_state") != "ready":
        reasons.append("BRANCH_NOT_READY")
    if branch.get("init_source") == "parent-data":
        reasons.append("PARENT_DATA_INHERITED")
    elif branch.get("init_source") != "schema-only":
        reasons.append("BRANCH_ORIGIN_NOT_VERIFIED")
    return reasons

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    parsed = json.loads(args.snapshot.read_text(encoding="utf-8"))
    issues = check(parsed) if isinstance(parsed, dict) else ["INVALID_SNAPSHOT"]
    print(json.dumps({
        "selection": "BLOCKED" if issues else "METADATA_CANDIDATE_ONLY",
        "issues": issues, "database_connected": False, "restore_authorized": False,
        "empty_database_verified": False, "gate2": "OPEN"
    }, indent=2))
    return 2 if issues else 0

if __name__ == "__main__":
    raise SystemExit(main())
