#!/usr/bin/env python3
"""OMEGA-001..100 evidence gate; no network, subprocesses or implicit promotion.

Local SHA256 confirms log integrity, not that a test/deployment was honest.
For VERIFIED entries a separately configured Ed25519 authority must sign a
canonical evidence receipt; no trust key is shipped with this repository.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path
from contextlib import contextmanager

EXPECTED = tuple(f"OMEGA-{n:03d}" for n in range(1, 101))
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
CATALOG_SHA256 = "d5a3a415efbfbf12eefd862f30d59ca33755add2f1a2859c76fc03b3c49824fc"
CATALOG_PATH = Path(__file__).resolve().parents[1] / "evidence" / "omega-100-spec-fingerprints.json"


class EvidenceError(ValueError):
    pass


def _unique_object_pairs(pairs: list[tuple[str, object]]) -> dict:
    """Fail closed on ambiguous JSON keys at every nested object level."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError("duplicate JSON property")
        result[key] = value
    return result


def _reject_nonfinite(value: str) -> object:
    raise EvidenceError("nonfinite JSON value forbidden")


@contextmanager
def _opened_regular(path: Path, max_bytes: int, error: str):
    """Check the descriptor used for the read, not only pathname metadata."""
    try:
        if path.is_symlink() or not path.is_file():
            raise EvidenceError(error)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
                raise EvidenceError(error)
            with os.fdopen(fd, "rb", closefd=False) as stream:
                yield stream
        finally:
            os.close(fd)
    except OSError as exc:
        raise EvidenceError(error) from exc


def _bounded_bytes(stream, limit: int, error: str):
    remaining = limit
    while chunk := stream.read(min(1024 * 1024, remaining + 1)):
        if len(chunk) > remaining:
            raise EvidenceError(error)
        remaining -= len(chunk)
        yield chunk


def _bounded_json_file(path: Path, max_bytes: int = 1024 * 1024) -> object:
    error = "missing, symlink, or oversized manifest"
    try:
        with _opened_regular(path, max_bytes, error) as stream:
            raw = b"".join(_bounded_bytes(stream, max_bytes, error))
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object_pairs,
            parse_constant=_reject_nonfinite,
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EvidenceError("invalid manifest JSON") from exc


def _load_catalog() -> dict[str, dict]:
    """Load only hashes; hardcoded canonical digest pins the reviewed master."""
    return _validate_catalog(_bounded_json_file(CATALOG_PATH))


def _validate_catalog(value: object) -> dict[str, dict]:
    if not isinstance(value, dict) or value.get("schema") != "omega.requirement.fingerprints.v1":
        raise EvidenceError("invalid requirement fingerprint catalog")
    rows = value.get("requirements")
    if not isinstance(rows, list) or len(rows) != 100:
        raise EvidenceError("invalid catalog row count")
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != {"id", "phase", "description_sha256"}:
            raise EvidenceError("invalid catalog entry")
        if row["id"] != EXPECTED[i] or not isinstance(row["phase"], str):
            raise EvidenceError("catalog requirement identity mismatch")
        if not isinstance(row["description_sha256"], str) or not SHA256.fullmatch(row["description_sha256"]):
            raise EvidenceError("invalid catalog fingerprint")
    canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != CATALOG_SHA256:
        raise EvidenceError("catalog checksum mismatch")
    return {r["id"]: r for r in rows}


def _verify_master_csv(path: Path, catalog: dict[str, dict]) -> None:
    """Read an operator-authorized local CSV export without publishing its text."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 500_000:
        raise EvidenceError("missing, symlink, or oversized master CSV")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            records = csv.reader(fh, strict=True)
            if next(records, None) != ["MADDE", "FAZ", "ÖZGÜN GEREKSİNİM"]:
                raise EvidenceError("invalid master CSV headers")
            count = 0
            for i, item in enumerate(records, 1):
                if i > 100 or len(item) != 3:
                    raise EvidenceError("invalid master CSV row")
                expected = catalog[EXPECTED[i - 1]]
                if item[0] != str(i) or item[1] != expected["phase"]:
                    raise EvidenceError("master source number/phase mismatch")
                if hashlib.sha256(item[2].encode("utf-8")).hexdigest() != expected["description_sha256"]:
                    raise EvidenceError("master source description fingerprint mismatch")
                count = i
            if count != 100:
                raise EvidenceError("master CSV requires 100 descriptions")
    except (OSError, UnicodeError, csv.Error) as exc:
        raise EvidenceError("invalid or unreadable master CSV") from exc


def _local_file(root: Path, relpath: str) -> Path:
    if not isinstance(relpath, str) or not relpath or len(relpath) > 240:
        raise EvidenceError("invalid evidence path")
    if "\\" in relpath or ":" in relpath or relpath.startswith("/"):
        raise EvidenceError("non-portable or absolute evidence path")
    p = Path(relpath)
    if relpath.startswith("./") or "//" in relpath or any(part in (".", "..", "") for part in p.parts):
        raise EvidenceError("path traversal")
    candidate = root / p
    current = root
    for part in p.parts:
        current = current / part
        if current.is_symlink():
            raise EvidenceError("evidence symlink forbidden")
    if not candidate.is_file() or not candidate.resolve().is_relative_to(root.resolve()):
        raise EvidenceError("evidence file missing or outside root")
    return candidate


def _hash_file(path: Path, limit_bytes: int = 25 * 1024 * 1024) -> str:
    error = "evidence log exceeds limit or is not a regular file"
    h = hashlib.sha256()
    with _opened_regular(path, limit_bytes, error) as source:
        for chunk in _bounded_bytes(source, limit_bytes, error):
            h.update(chunk)
    return h.hexdigest()


def _trusted_key(path: Path):
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    error = "invalid trust-root file"
    with _opened_regular(path, 4096, error) as stream:
        key = load_pem_public_key(b"".join(_bounded_bytes(stream, 4096, error)))
    if not isinstance(key, Ed25519PublicKey):
        raise EvidenceError(error)
    return key


SCOPE_FIELDS = {"source_commit", "run_id", "test_log_sha256", "device", "reviewer"}


def load_review_scope(path: Path, expected_sha256: str) -> dict:
    """Load a separately approved input, pinned outside the receipt manifest."""
    if not isinstance(expected_sha256, str) or not SHA256.fullmatch(expected_sha256):
        raise EvidenceError("review scope requires a pinned SHA256")
    error = "invalid review scope file"
    with _opened_regular(path, 1024 * 1024, error) as stream:
        raw = b"".join(_bounded_bytes(stream, 1024 * 1024, error))
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise EvidenceError("review scope SHA256 mismatch")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object_pairs,
                           parse_constant=_reject_nonfinite)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise EvidenceError(error) from exc
    return _validate_scope(value)


def _validate_scope(value: object) -> dict:
    if (not isinstance(value, dict) or set(value) != {"schema", "owner_key_sha256", "auditor_key_sha256", "requirements"}
        or value["schema"] != "omega.acceptance.review-scope.v1"):
        raise EvidenceError("invalid review scope schema")
    for name in ("owner_key_sha256", "auditor_key_sha256"):
        if not isinstance(value[name], str) or not SHA256.fullmatch(value[name]):
            raise EvidenceError("invalid trust-root fingerprint")
    if value["owner_key_sha256"] == value["auditor_key_sha256"]:
        raise EvidenceError("review scope must pin independent trust roots")
    rows = value["requirements"]
    if not isinstance(rows, dict) or not rows or not rows.keys() <= set(EXPECTED):
        raise EvidenceError("invalid review scope requirements")
    for proof in rows.values():
        if not isinstance(proof, dict) or set(proof) != SCOPE_FIELDS:
            raise EvidenceError("invalid review scope row")
        for k, pattern in (("source_commit", COMMIT), ("test_log_sha256", SHA256)):
            if not isinstance(proof[k], str) or not pattern.fullmatch(proof[k]):
                raise EvidenceError("invalid scope source or log digest")
        for k, limit in (("run_id", 160), ("device", 120), ("reviewer", 120)):
            if not isinstance(proof[k], str) or not proof[k].strip() or len(proof[k]) > limit:
                raise EvidenceError("invalid scope test identity")
    return value


def _verified(row: dict, root: Path, trusted_key_path: Path | None, owner_key_path: Path | None,
              expected_digest: str, review_scope: dict | None = None) -> str | None:
    proof = row.get("proof")
    if not isinstance(proof, dict):
        return "missing proof object"
    keys = {"requirement_sha256", "source_commit", "test_log_path", "test_log_sha256", "run_id", "reviewer", "device", "owner_accepted", "signature", "owner_signature"}
    if keys - proof.keys():
        return "incomplete evidence receipt"
    if proof.keys() - keys:
        return "unexpected unsigned proof fields"
    if proof["requirement_sha256"] != expected_digest:
        return "signed evidence describes wrong requirement text"
    if not isinstance(proof["source_commit"], str) or not COMMIT.fullmatch(proof["source_commit"]):
        return "invalid source commit SHA"
    if not isinstance(proof["test_log_sha256"], str) or not SHA256.fullmatch(proof["test_log_sha256"]):
        return "invalid log SHA256"
    if not isinstance(proof["run_id"], str) or not proof["run_id"].strip() or len(proof["run_id"]) > 160:
        return "missing exact test run ID"
    if not isinstance(proof["reviewer"], str) or not proof["reviewer"].strip() or len(proof["reviewer"]) > 120:
        return "missing independent reviewer"
    if not isinstance(proof["device"], str) or not proof["device"].strip() or len(proof["device"]) > 120:
        return "missing test device/platform"
    if proof["owner_accepted"] is not True:
        return "no owner acceptance"
    if review_scope is not None:
        expected = review_scope["requirements"].get(row["id"])
        if expected is None or any(proof[k] != expected[k] for k in SCOPE_FIELDS):
            return "receipt does not match separately pinned test scope"
    try:
        actual = _hash_file(_local_file(root, proof["test_log_path"]))
        if actual != proof["test_log_sha256"]:
            return "test log checksum mismatch"
    except (EvidenceError, OSError) as exc:
        return str(exc)
    if trusted_key_path is None or owner_key_path is None:
        return "independent auditor and owner public keys not configured"
    try:
        payload = {k: proof[k] for k in sorted(keys - {"signature", "owner_signature"})}
        message = json.dumps({"requirement_id": row["id"], "proof": payload}, sort_keys=True, separators=(",", ":")).encode("utf-8")
        key = _trusted_key(trusted_key_path)
        owner_key = _trusted_key(owner_key_path)
        if owner_key.public_bytes_raw() == key.public_bytes_raw():
            return "owner and auditor keys must be independent Ed25519 identities"
        if review_scope is not None and (
            hashlib.sha256(key.public_bytes_raw()).hexdigest() != review_scope["auditor_key_sha256"]
            or hashlib.sha256(owner_key.public_bytes_raw()).hexdigest() != review_scope["owner_key_sha256"]
        ):
            return "trust roots do not match separately pinned review scope"
        signature = base64.b64decode(proof["signature"], validate=True)
        owner_signature = base64.b64decode(proof["owner_signature"], validate=True)
        key.verify(signature, message)
        owner_key.verify(owner_signature, message)
    except Exception:
        return "independent signature invalid or unavailable"
    return None


def evaluate(manifest: object, root: Path, trusted_key_path: Path | None = None, owner_key_path: Path | None = None, *, review_scope: dict | None = None) -> dict:
    if review_scope is not None:
        review_scope = _validate_scope(review_scope)
    if not isinstance(manifest, dict) or manifest.get("schema") != "omega.acceptance.v1":
        raise EvidenceError("invalid acceptance schema")
    rows = manifest.get("requirements")
    if not isinstance(rows, list) or len(rows) != 100:
        raise EvidenceError("must contain exactly 100 requirements")
    ids = [r.get("id") if isinstance(r, dict) else None for r in rows]
    if ids != list(EXPECTED):
        raise EvidenceError("requirements must be exactly OMEGA-001..100, ordered and unique")
    catalog = _load_catalog()
    findings, accepted = [], 0
    for row in rows:
        if row.get("status") not in {"BLOCKED", "VERIFIED"}:
            raise EvidenceError(f"{row['id']}: invalid status")
        if row["status"] == "VERIFIED":
            reason = _verified(row, root, trusted_key_path, owner_key_path, catalog[row["id"]]["description_sha256"], review_scope)
        else:
            reason = row.get("reason")
            if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
                raise EvidenceError(f"{row['id']}: missing bounded blocking reason")
        if reason is None:
            accepted += 1
            verdict = "VERIFIED"
        else:
            verdict = "BLOCKED"
        findings.append({"id": row["id"], "verdict": verdict, "reason": reason})
    return {"schema": "omega.acceptance.verdict.v1", "evaluated": 100,
            "verified": accepted, "blocked": 100 - accepted,
            "review_mode": "SCOPED_OFFLINE" if review_scope is not None else "LEGACY_OFFLINE",
            "requirements_verified": accepted == 100,
            # No signed build/deploy/smoke/rollback receipt verifier exists in this
            # repository. Signed per-requirement test logs do not prove deployment.
            "production_accepted": False,
            "production_admission": "DENIED_NO_DEPLOYMENT_ATTESTATION",
            "findings": findings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline 100-step acceptance proof gate")
    parser.add_argument("--manifest", type=Path, default=Path("evidence/omega-100-acceptance.json"))
    parser.add_argument("--evidence-root", type=Path, default=Path("."))
    parser.add_argument("--master-csv", type=Path, help="authorized, local original 100-step CSV; text is not published")
    parser.add_argument("--trusted-pubkey", type=Path, help="independent auditor Ed25519 PEM, not bundled")
    parser.add_argument("--owner-pubkey", type=Path, help="owner Ed25519 PEM, not bundled")
    parser.add_argument("--review-scope", type=Path, help="operator-approved JSON pins for keys and per-row evidence")
    parser.add_argument("--review-scope-sha256", help="scope digest obtained independently of receipt")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--enforce", action="store_true", help="production admission: deny until signed deployment/rollback attestation is implemented")
    modes.add_argument("--enforce-requirements", action="store_true", help="exit nonzero unless all 100 requirement proofs verify (never grants production)")
    args = parser.parse_args(argv)
    try:
        if (args.review_scope is None) != (args.review_scope_sha256 is None):
            raise EvidenceError("both review scope path and pinned SHA256 are required")
        scope = load_review_scope(args.review_scope, args.review_scope_sha256) if args.review_scope is not None else None
        result = evaluate(_bounded_json_file(args.manifest), args.evidence_root, args.trusted_pubkey,
                          args.owner_pubkey, review_scope=scope)
        if args.master_csv is not None:
            _verify_master_csv(args.master_csv, _load_catalog())
        result["master_source_verified"] = args.master_csv is not None
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        if args.enforce:
            return 0 if result["production_accepted"] else 1
        if args.enforce_requirements:
            return 0 if result["requirements_verified"] else 1
        return 0
    except EvidenceError as exc:
        print(json.dumps({"schema": "omega.acceptance.verdict.v1", "error": str(exc),
                          "production_accepted": False}, ensure_ascii=False), file=sys.stdout)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
