import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from omega_runtime.local_execution_claim import ClaimError, LocalExecutionClaims, signed_bytes


class LocalExecutionClaimTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name) / "claim.sqlite3"
        self.keys = {r: Ed25519PrivateKey.generate() for r in ("owner", "auditor")}
        self.pub = {r+"_key": k.public_key().public_bytes_raw() for r,k in self.keys.items()}
        self.audience = "test-ledger-1"
        self.store = self.reopen()
        self.plan = hashlib.sha256(b"reviewed fixture").hexdigest()
        self.store.register("job", self.plan)
        self.permit = dict(schema="omega.local.execution-claim.v1", purpose="CLAIM_LOCAL_ONLY",
            audience=self.audience, task="job", plan_sha256=self.plan, nonce="1"*64,
            issued_at=1000, expires_at=1060)

    def reopen(self):
        return LocalExecutionClaims(self.path, self.audience, **self.pub)

    def sign(self, p):
        return {r:k.sign(signed_bytes(p,r)) for r,k in self.keys.items()}

    def claim(self, p=None, now=1010, store=None):
        p = self.permit if p is None else p
        with patch("omega_runtime.local_execution_claim.time.time", return_value=now):
            return (store or self.store).claim(p,self.sign(p))

    def test_persistent_replay_after_reopen(self):
        self.assertEqual(self.claim(), "CLAIMED")
        with self.assertRaisesRegex(ClaimError, "nonce already consumed"):
            self.claim(store=self.reopen())

    def test_concurrent_different_nonces_one_task(self):
        stores = [self.reopen() for _ in range(8)]
        def run(i):
            p = self.permit | {"nonce": f"{i:064x}"}
            try:
                return stores[i].claim(p,self.sign(p))
            except ClaimError:
                return "DENIED"
        with patch("omega_runtime.local_execution_claim.time.time",return_value=1010):
            with ThreadPoolExecutor(8) as pool:
                got = list(pool.map(run,range(8)))
        self.assertEqual(got.count("CLAIMED"),1)
        self.assertEqual(got.count("DENIED"),7)

    def test_atomic_rollback_on_nonce_write_failure(self):
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER fail_nonce BEFORE INSERT ON local_execution_nonces_v1
                          BEGIN SELECT RAISE(ABORT,'synthetic failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.claim()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT state FROM local_execution_tasks_v1").fetchone(),("PENDING",))
            self.assertEqual(db.execute("SELECT count(*) FROM local_execution_nonces_v1").fetchone(),(0,))
            db.execute("DROP TRIGGER fail_nonce")
        self.assertEqual(self.claim(),"CLAIMED")

    def test_time_boundaries_and_no_consumption_when_denied(self):
        for now in (999,1060):
            with self.assertRaisesRegex(ClaimError,"expired"):
                self.claim(now=now)
        self.assertEqual(self.claim(now=1000),"CLAIMED")

    def test_wrong_plan_cannot_consume_nonce(self):
        with self.assertRaisesRegex(ClaimError,"mismatched"):
            self.claim(self.permit | {"plan_sha256":"a"*64})
        self.assertEqual(self.claim(),"CLAIMED")

    def test_offline_receipt_never_permit(self):
        with self.assertRaisesRegex(ClaimError,"invalid execution permit"):
            self.claim(self.permit | {"schema":"omega.acceptance.v1"})

    def test_wrong_audience_and_same_public_key(self):
        with self.assertRaisesRegex(ClaimError,"audience mismatch"):
            LocalExecutionClaims(self.path,"other-audience",**self.pub)
        with self.assertRaisesRegex(ClaimError,"trust configuration"):
            LocalExecutionClaims(self.path,self.audience,owner_key=self.pub["owner_key"],auditor_key=self.pub["owner_key"])

    def test_role_separation(self):
        p = self.permit
        sig = self.sign(p)
        sig["auditor"] = self.keys["auditor"].sign(signed_bytes(p,"owner"))
        with self.assertRaisesRegex(ClaimError,"signature invalid"):
            self.store.claim(p,sig)

    def test_nonce_is_global_within_audience(self):
        self.store.register("job-other",self.plan)
        self.claim()
        with self.assertRaisesRegex(ClaimError,"nonce already consumed"):
            self.claim(self.permit | {"task":"job-other"})
        self.assertEqual(self.claim(self.permit | {"task":"job-other","nonce":"2"*64}),"CLAIMED")

    def test_existing_ledger_rejects_rotated_keys(self):
        different = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        with self.assertRaisesRegex(ClaimError,"pinned trust roots changed"):
            LocalExecutionClaims(self.path,self.audience,owner_key=different,auditor_key=self.pub["auditor_key"])
        self.assertEqual(self.claim(),"CLAIMED")
