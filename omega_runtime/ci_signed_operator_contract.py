"""Process-level signed task tests against the verified V34 runtime export."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from omega_runtime.local_execution_claim import signed_bytes

ROOT = Path(__file__).resolve().parents[1]


class SignedOperatorContract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        self.keys = {role:Ed25519PrivateKey.generate() for role in ("owner","auditor")}
        self.pub = {}
        for role,key in self.keys.items():
            self.pub[role] = self.root/(role+".hex")
            self.pub[role].write_text(key.public_key().public_bytes_raw().hex(),encoding="ascii")
        self.configure_args = ["configure-signed","--owner-public-hex",str(self.pub["owner"]),
                               "--auditor-public-hex",str(self.pub["auditor"])]
        self.config = self.ok(*self.configure_args)

    def call(self,*argv,text=None):
        return subprocess.run([sys.executable,"-I","-B",str(ROOT/"omega_runtime/operator_cli.py"),
                               "--state-dir",str(self.state),*argv], input=text,text=True,
                              capture_output=True,timeout=15,check=False)

    def ok(self,*argv,text=None):
        r = self.call(*argv,text=text)
        self.assertEqual(r.returncode,0,r.stderr)
        return json.loads(r.stdout)

    def submit(self, idem, text):
        ident = self.ok("submit","--idempotency-key",idem,text=text)["id"]
        plan = self.ok("inspect",ident)["plan"]["expected_sha256"]
        return ident,plan

    def write_permit(self,job,plan,file,nonce=None,ts=None):
        now = int(time.time()) if ts is None else ts
        permit = dict(schema="omega.local.execution-claim.v1", purpose="CLAIM_LOCAL_ONLY",
            audience=self.config["audience"],task=job, plan_sha256=plan,
            nonce=nonce or hashlib.sha256(file.encode()).hexdigest(),issued_at=now-1,expires_at=now+60)
        envelope = {"permit":permit,"signatures":
                    {r:k.sign(signed_bytes(permit,r)).hex() for r,k in self.keys.items()}}
        path = self.root/file
        path.write_text(json.dumps(envelope),encoding="utf-8")
        return str(path)

    def test_exact_target_hash_and_durable_replay(self):
        other,_ = self.submit("first","stay pending")
        target,plan = self.submit("target","İmzalı görev")
        file = self.write_permit(target,plan,"permit.json")
        res = self.ok("signed-run","--permit",file)
        self.assertEqual((res["id"],res["sha256"]),(target,hashlib.sha256("İmzalı görev".encode()).hexdigest()))
        self.assertTrue(res["review"]["accepted"])
        self.assertFalse(res["independent_acceptance"])
        looked = self.ok("inspect",target)
        self.assertEqual((looked["attempts"],looked["audit_event"]["sha256"]),(1,res["audit_event_sha256"]))
        self.assertIn("signed_execution",looked)
        self.assertEqual(self.ok("inspect",other)["status"],"WAITING_APPROVAL")
        self.assertIn("already consumed",self.call("signed-run","--permit",file).stderr)
        self.assertEqual(self.ok(*self.configure_args),self.config)

    def test_concurrent_processes_cannot_run_twice(self):
        ident,plan = self.submit("race","public fixture")
        files = [self.write_permit(ident,plan,f"race-{k}") for k in range(8)]
        with ThreadPoolExecutor(8) as pool:
            outputs=list(pool.map(lambda f:self.call("signed-run","--permit",f),files))
        self.assertEqual(sum(r.returncode == 0 for r in outputs),1)
        self.assertTrue(all(r.returncode == 0 or "not awaiting approval" in r.stderr for r in outputs))
        with sqlite3.connect(self.state/"tasks.sqlite3") as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM signed_lane_nonces_v1").fetchone(),(1,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM atomic_audit_events").fetchone(),(1,))

    def test_atomic_when_audit_insert_fails(self):
        ident,plan = self.submit("rollback","fixture")
        path = self.write_permit(ident,plan,"rollback.json")
        with sqlite3.connect(self.state/"tasks.sqlite3") as db:
            db.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON atomic_audit_events BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assertNotEqual(self.call("signed-run","--permit",path).returncode,0)
        with sqlite3.connect(self.state/"tasks.sqlite3") as db:
            self.assertEqual(db.execute("SELECT status,attempts FROM jobs WHERE id=?",(ident,)).fetchone(),
                             ("WAITING_APPROVAL",0))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM signed_lane_nonces_v1").fetchone(),(0,))
            db.execute("DROP TRIGGER fail_audit")
        self.assertEqual(self.ok("signed-run","--permit",path)["status"],"DONE")

    def test_downgrade_pause_expiry_and_wrong_plan(self):
        ident,plan = self.submit("flags","fixture")
        file=self.write_permit(ident,plan,"flags.json")
        self.assertIn("signed permit required",self.call("approve",ident,"--expected-sha256",plan).stderr)
        self.assertIn("signed permit required",self.call("run").stderr)
        self.ok("pause")
        self.assertIn("paused",self.call("signed-run","--permit",file).stderr)
        self.ok("resume")
        expired=self.write_permit(ident,plan,"expired.json",ts=int(time.time())-61)
        self.assertIn("expired",self.call("signed-run","--permit",expired).stderr)
        wrong=self.write_permit(ident,"0"*64,"wrong.json")
        self.assertIn("does not match",self.call("signed-run","--permit",wrong).stderr)
        self.assertEqual(self.ok("signed-run","--permit",file)["status"],"DONE")

    def test_malformed_envelope_is_not_executed(self):
        bad=self.root/"dup.json"
        bad.write_text('{"permit":{},"permit":{},"signatures":{}}',encoding="ascii")
        self.assertIn("Yinelenen",self.call("signed-run","--permit",str(bad)).stderr)
