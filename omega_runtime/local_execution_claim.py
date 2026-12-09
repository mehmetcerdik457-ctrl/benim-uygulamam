"""Durable admission for approved local tasks only; does not execute external work.

Offline acceptance receipts are deliberately not execution permits. This store
only transitions a previously reviewed task from PENDING to CLAIMED. A trusted
local runner must decide how to handle a crash after claim; no automatic retry.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

FIELDS = {"schema", "purpose", "audience", "task", "plan_sha256", "nonce", "issued_at", "expires_at"}

class ClaimError(ValueError):
    pass

def signed_bytes(permit, role):
    return b"OMEGA-LOCAL-EXECUTION-CLAIM-V1\0" + role.encode("ascii") + b"\0" + json.dumps(
        permit, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")

def _match(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None

def _keys_ok(owner, auditor):
    return type(owner) is bytes and type(auditor) is bytes and len(owner) == len(auditor) == 32 and owner != auditor

def validate_execution_permit(permit, signatures, audience, keys):
    """Verify role-separated permit signatures; caller enforces time in its transaction."""
    if (not isinstance(permit, dict) or permit.keys() != FIELDS
        or permit["schema"] != "omega.local.execution-claim.v1" or permit["purpose"] != "CLAIM_LOCAL_ONLY"
        or permit["audience"] != audience
        or not _match(permit["task"], r"[a-zA-Z0-9_-]{1,128}")
        or not _match(permit["plan_sha256"], r"[a-f0-9]{64}")
        or not _match(permit["nonce"], r"[a-f0-9]{64}")):
        raise ClaimError("invalid execution permit")
    issued, expires = permit["issued_at"], permit["expires_at"]
    if type(issued) is not int or type(expires) is not int or not 1 <= expires-issued <= 120:
        raise ClaimError("invalid execution window")
    if (not isinstance(signatures, dict) or signatures.keys() != {"owner","auditor"}
        or any(type(s) is not bytes or len(s) != 64 for s in signatures.values())):
        raise ClaimError("two execution signatures required")
    for role, key in zip(("owner","auditor"), keys):
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(signatures[role], signed_bytes(permit,role))
        except InvalidSignature as exc:
            raise ClaimError("execution signature invalid") from exc
    return issued, expires


class LocalExecutionClaims:
    """Use a private durable filesystem; SQLite serializes independent runners."""
    def __init__(self, db_path, audience, *, owner_key, auditor_key):
        self.path = Path(db_path)
        if not self.path.is_absolute() or self.path.exists() and not self.path.is_file():
            raise ClaimError("persistent database path required")
        if self.path.is_symlink() or not _match(audience, r"[a-zA-Z0-9_-]{8,100}") or not _keys_ok(owner_key, auditor_key):
            raise ClaimError("invalid execution trust configuration")
        self.audience, self.keys = audience, (owner_key, auditor_key)
        with closing(self._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS local_execution_tasks_v1 (
                task TEXT PRIMARY KEY, plan_sha256 TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('PENDING','CLAIMED'))
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS local_execution_nonces_v1 (
                nonce TEXT PRIMARY KEY, task TEXT NOT NULL UNIQUE,
                permit_sha256 TEXT NOT NULL, claimed_at INTEGER NOT NULL,
                FOREIGN KEY(task) REFERENCES local_execution_tasks_v1(task)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS local_execution_identity_v1 (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                audience TEXT NOT NULL, owner_sha256 TEXT NOT NULL, auditor_sha256 TEXT NOT NULL
            )""")
            identity = (audience, hashlib.sha256(owner_key).hexdigest(), hashlib.sha256(auditor_key).hexdigest())
            db.execute("INSERT OR IGNORE INTO local_execution_identity_v1 VALUES (1, ?, ?, ?)", identity)
            if db.execute("SELECT audience,owner_sha256,auditor_sha256 FROM local_execution_identity_v1").fetchone() != identity:
                raise ClaimError("ledger audience mismatch or pinned trust roots changed")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def register(self, task, plan_sha256):
        """Trusted local enqueue; never callable through untrusted network input."""
        if not _match(task, r"[a-zA-Z0-9_-]{1,128}") or not _match(plan_sha256, r"[a-f0-9]{64}"):
            raise ClaimError("invalid task or plan")
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO local_execution_tasks_v1 VALUES (?, ?, 'PENDING')", (task,plan_sha256))
            if db.execute("SELECT plan_sha256 FROM local_execution_tasks_v1 WHERE task=?", (task,)).fetchone() != (plan_sha256,):
                raise ClaimError("existing task has a different reviewed plan")

    def claim(self, permit, signatures):
        if type(permit) is dict:
            permit = permit.copy()
        if type(signatures) is dict:
            signatures = signatures.copy()
        issued, expires = validate_execution_permit(permit, signatures, self.audience, self.keys)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            if not issued <= now < expires:
                raise ClaimError("execution permit expired or not yet valid")
            if db.execute("SELECT 1 FROM local_execution_nonces_v1 WHERE nonce=?", (permit["nonce"],)).fetchone():
                raise ClaimError("execution nonce already consumed")
            if db.execute("""UPDATE local_execution_tasks_v1 SET state='CLAIMED'
                WHERE task=? AND plan_sha256=? AND state='PENDING'""",
                (permit["task"],permit["plan_sha256"])).rowcount != 1:
                raise ClaimError("task absent, mismatched, or already claimed")
            db.execute("INSERT INTO local_execution_nonces_v1 VALUES (?,?,?,?)",
                (permit["nonce"],permit["task"],hashlib.sha256(signed_bytes(permit,"audit")).hexdigest(),now))
        return "CLAIMED"
