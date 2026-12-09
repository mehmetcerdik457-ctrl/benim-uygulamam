#!/usr/bin/env python3
"""Reconcile 100 roadmap IDs with historical engineering evidence, not acceptance."""
import argparse
import csv
import json
from pathlib import Path

try:
    from .omega_source_index import GitSnapshot, IndexDenied, SHA
    from .omega_acceptance_gate import (_load_catalog, _bounded_json_file, _validate_catalog,
        _unique_object_pairs, _reject_nonfinite, EvidenceError, EXPECTED)
except ImportError:  # direct repository script invocation
    from omega_source_index import GitSnapshot, IndexDenied, SHA
    from omega_acceptance_gate import (_load_catalog, _bounded_json_file, _validate_catalog,
        _unique_object_pairs, _reject_nonfinite, EvidenceError, EXPECTED)

CHECKPOINT_PATH = b"evidence/omega-engineering-checkpoints.json"
CHECKPOINT_FIELDS = {"id","requirement_sha256","commit","ci_run_id","paths"}


def checkpoint_rows(snapshot, commit, data, *, catalog=None, target=None):
    if catalog is None:
        catalog = _load_catalog()
    rows = data.get("rows") if isinstance(data,dict) else None
    if (not isinstance(rows,list) or len(rows)>100
            or data.get("schema")!="omega.engineering-checkpoints.v1"):
        raise EvidenceError("invalid engineering checkpoint registry")
    try:
        if target is None:
            target = snapshot.tree(commit,python_only=False,include_mode=True)
        result = {}
        for r in rows:
            if not isinstance(r,dict) or set(r)!=CHECKPOINT_FIELDS:
                raise EvidenceError("invalid engineering checkpoint fields")
            k, origin, run, paths = (r[x] for x in ("id","commit","ci_run_id","paths"))
            if (not isinstance(k,str) or k not in catalog or k in result
                    or r["requirement_sha256"]!=catalog[k]["description_sha256"]
                    or not isinstance(origin,str) or not SHA.fullmatch(origin)
                    or type(run) is not int or not 0<run<10**16
                    or not isinstance(paths,list) or not 1<=len(paths)<=32
                    or any(not isinstance(p,str) or not 1<=len(p)<=256 for p in paths)
                    or len(paths)!=len(set(paths))):
                raise EvidenceError("invalid engineering checkpoint binding")
            snapshot.read(["merge-base","--is-ancestor",origin,commit],0)
            historical = snapshot.tree(origin,python_only=False,include_mode=True)
            names = [p.encode("utf-8") for p in paths]
            if any(p not in historical for p in names):
                raise EvidenceError("checkpoint path not a regular tracked file at source")
            same = all(historical[p]==target.get(p) for p in names)
            result[k] = {
                "commit":origin,"paths":paths,"ci_run_id":run,
                "ci_record":"RECORDED_NOT_REQUERIED",
                "source_match":"SAME_TRACKED_BLOBS" if same else "HISTORICAL_ONLY_SOURCE_CHANGED",
            }
    except (IndexDenied,ValueError) as exc:
        if isinstance(exc,EvidenceError):
            raise
        raise EvidenceError("checkpoint commit or content unavailable") from exc
    return result


def _committed_json(snapshot, tree, path):
    try:
        record = tree.get(path)
        if record is None:
            raise EvidenceError("review input not a regular tracked file")
        return json.loads(snapshot.blob(record[0], 128 * 1024).decode("utf-8"),
                          object_pairs_hook=_unique_object_pairs, parse_constant=_reject_nonfinite)
    except (IndexDenied, ValueError) as exc:
        if isinstance(exc, EvidenceError):
            raise
        raise EvidenceError("invalid committed review input") from exc


def build(root: Path, historical_csv: Path | None = None, *, checkpoint_commit: str | None = None):
    manifest_path = b"evidence/omega-100-acceptance.json"
    prior_path = b"evidence/omega-100-candidate-evidence-map-20261201.json"
    if checkpoint_commit is not None:
        snapshot = GitSnapshot(root)
        try:
            tree = snapshot.tree(checkpoint_commit, python_only=False, include_mode=True)
        except IndexDenied as exc:
            raise EvidenceError("review commit unavailable") from exc
        catalog = _validate_catalog(_committed_json(snapshot, tree, b"evidence/omega-100-spec-fingerprints.json"))
        manifest = _committed_json(snapshot, tree, manifest_path)
        prior = _committed_json(snapshot, tree, prior_path)
        checkpoints = checkpoint_rows(snapshot, checkpoint_commit,
                                      _committed_json(snapshot, tree, CHECKPOINT_PATH),
                                      catalog=catalog, target=tree)
    else:
        tree = None
        catalog = _load_catalog()
        manifest = _bounded_json_file(root / manifest_path.decode())
        prior = _bounded_json_file(root / prior_path.decode())
        checkpoints = {}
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
        if tree is not None:
            return p.encode("utf-8") in tree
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
            "engineering_checkpoint": checkpoints.get(k),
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
            "inventory_inputs":"COMMITTED_GIT" if tree is not None else "WORKTREE",
            "historical_csv_input":"EXTERNAL_LOCAL" if historical_csv else None,
            "checkpoint_snapshot":checkpoint_commit,"engineering_checkpoint_count":len(checkpoints),
            "historical_rows_imported":len(gaps), "production_accepted_count":0,"rows":rows}

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--historical-csv",type=Path)
    parser.add_argument("--checkpoint-commit",help="Read review inputs and references from this exact Git snapshot; does not verify live CI")
    args=parser.parse_args()
    print(json.dumps(build(args.root,args.historical_csv,checkpoint_commit=args.checkpoint_commit),ensure_ascii=False,indent=2))
