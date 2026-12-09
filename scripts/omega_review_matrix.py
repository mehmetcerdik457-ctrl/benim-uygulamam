#!/usr/bin/env python3
"""Reconcile 100 roadmap IDs with historical engineering evidence, not acceptance."""
import argparse
import csv
import json
from pathlib import Path

try:
    from .omega_acceptance_gate import _load_catalog, _bounded_json_file, EvidenceError, EXPECTED
except ImportError:  # direct repository script invocation
    from omega_acceptance_gate import _load_catalog, _bounded_json_file, EvidenceError, EXPECTED

def build(root: Path, historical_csv: Path | None = None):
    catalog = _load_catalog()
    manifest = _bounded_json_file(root/"evidence/omega-100-acceptance.json")
    prior = _bounded_json_file(root/"evidence/omega-100-candidate-evidence-map-20261201.json")
    if [r["id"] for r in manifest["requirements"]] != list(EXPECTED) or [r["id"] for r in prior["requirements"]] != list(EXPECTED):
        raise EvidenceError("roadmap has missing, duplicate, or reordered requirements")
    gaps = {}
    if historical_csv:
        if historical_csv.is_symlink() or not historical_csv.is_file() or historical_csv.stat().st_size > 500_000:
            raise EvidenceError("invalid historical CSV")
        with historical_csv.open(encoding="utf-8-sig",newline="") as f:
            for r in csv.DictReader(f,strict=True):
                k = r.get("id")
                if (k in gaps or k not in catalog or r.get("description_sha256") != catalog[k]["description_sha256"]
                    or r.get("production_acceptance") != "BLOCKED"):
                    raise EvidenceError("historical CSV has wrong, repeated, or promoted requirement")
                gaps[k] = r
        if len(gaps) != 39:
            raise EvidenceError("exactly 39 historical rows are required")
    def exists(p):
        file = Path(p)
        return not file.is_absolute() and ".." not in file.parts and (root/file).is_file()
    rows = []
    for m,h in zip(manifest["requirements"],prior["requirements"]):
        k = m["id"]
        ref = catalog[k]
        if h["requirement_sha256"] != ref["description_sha256"]:
            raise EvidenceError("candidate map fingerprint mismatch")
        historical = gaps.get(k)
        referenced = {p for item in h["candidate_evidence"] for p in item["paths"]}
        if historical:
            for column in ("archived_reference_files","unresolved_historical_paths","present_test_path_not_run_for_this_matrix"):
                value = json.loads(historical[column])
                if not isinstance(value,list) or any(not isinstance(p,str) for p in value):
                    raise EvidenceError("invalid historical path list")
                referenced.update(value)
        rows.append({
            "id": k, "phase": ref["phase"], "requirement_sha256": ref["description_sha256"],
            "historical_status": h["historical_0_1_5"],
            "prior_engineering_observations": h["candidate_evidence"],
            "historical_gap": historical["blocker_detail"] if historical else None,
            "current_tree_references_found": sorted(p for p in referenced if exists(p)),
            "test_paths_found_not_executed_by_this_inventory": sorted(p for p in referenced if p.startswith(("tests/","backend/tests/")) and exists(p)),
            "unresolved_historical_paths": sorted(p for p in referenced if not exists(p)),
            "implementation_review": "REFERENCES_ONLY_NOT_IMPLEMENTATION_ACCEPTED" if referenced else "SPECIFIC_EVIDENCE_NOT_RECONCILED",
            "required_acceptance": historical["expected_external_proof"] if historical else
                "Independently attest exact requirement, candidate source, test, runtime and owner approval.",
            "production_status": "BLOCKED",
        })
    return {"schema":"omega.pr164.review-matrix.v1","source_map_version":prior["candidate_commit"],
            "scope": {"original":list(EXPECTED), "extra_roadmap":"AI_MASTER_ROADMAP.md",
                      "connectors":"docs/OMEGA_LOCAL_CONNECTORS_TR.md"},
            "historical_rows_imported":len(gaps), "production_accepted_count":0,"rows":rows}

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--historical-csv",type=Path)
    args=parser.parse_args()
    print(json.dumps(build(args.root,args.historical_csv),ensure_ascii=False,indent=2))
