"""Run against the actual exported V34 source in the dedicated workflow."""

import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OperatorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / "private"

    def invoke(self, *args, text=None, succeeds=True):
        result = subprocess.run(
            ["sh", str(ROOT / "scripts/omega-task.sh"), "--state-dir", str(self.state), *args],
            check=False, capture_output=True, text=True, input=text, timeout=8,
        )
        if not succeeds:
            self.assertEqual(result.returncode, 1, result.stdout)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def submit(self, key="fixture", text="genel sınama"):
        return self.invoke("submit", "--idempotency-key", key, text=text)["id"]

    def approve(self, ident):
        staged = self.invoke("inspect", ident)
        return self.invoke("approve", ident, "--expected-sha256", staged["plan"]["expected_sha256"])

    def test_lifecycle_approval_pause_resume_and_receipt(self):
        text = "genel sınama"
        ident = self.submit()
        self.assertEqual(self.submit(), ident)
        self.assertEqual(self.invoke("run")["reason"], "QUEUE_EMPTY")
        self.assertIn("digest does not match", self.invoke(
            "approve", ident, "--expected-sha256", "0" * 64, succeeds=False,
        ))
        self.assertEqual(self.invoke("inspect", ident)["status"], "WAITING_APPROVAL")
        self.assertEqual(self.approve(ident)["status"], "READY")
        self.assertTrue(self.invoke("pause")["paused"])
        self.assertEqual(self.invoke("run")["reason"], "STOP_REQUESTED")
        self.assertEqual(self.invoke("list")["jobs"][0]["status"], "READY")
        self.assertFalse(self.invoke("resume")["paused"])
        result = self.invoke("run")["results"][0]
        self.assertEqual(result["sha256"], hashlib.sha256(text.encode()).hexdigest())
        self.assertTrue(result["review"]["accepted"])
        observed = self.invoke("inspect", ident)
        self.assertEqual(observed["audit_event"]["status"], "DONE")
        self.assertEqual(observed["attempts"], 1)
        self.assertFalse(observed["independent_acceptance"])
        self.assertNotIn(text, json.dumps(observed, ensure_ascii=False))

    def test_pagination_and_cancellation(self):
        initial, following = self.submit(), self.submit("second")
        self.assertEqual(self.invoke("cancel", initial)["status"], "CANCELLED")
        first = self.invoke("list", "--limit", "1")
        self.assertEqual(first["next_after"], initial)
        second = self.invoke("list", "--limit", "1", "--after", initial)
        self.assertEqual(second["jobs"][0]["id"], following)
        self.assertIsNone(second["next_after"])
        self.assertEqual(self.invoke("run")["results"], [])

    def test_changed_plan_and_audit_deny_dispatch(self):
        ident = self.submit()
        plan = self.approve(ident)["plan"]
        with sqlite3.connect(self.state / "tasks.sqlite3") as db:
            db.execute("UPDATE job_plans SET plan_json=? WHERE job_id=?", (
                json.dumps({**plan, "expected_sha256": "0" * 64}), ident,
            ))
        self.assertIn("stored plan", self.invoke("run", succeeds=False))
        self.assertEqual(self.invoke("list")["jobs"][0]["status"], "READY")
        with sqlite3.connect(self.state / "tasks.sqlite3") as db:
            db.execute("UPDATE job_plans SET plan_json=? WHERE job_id=?", (json.dumps(plan), ident))
        self.invoke("run")
        with sqlite3.connect(self.state / "tasks.sqlite3") as db:
            db.execute("UPDATE atomic_audit_events SET event_hash='bad'")
        self.assertIn("audit chain invalid", self.invoke("inspect", ident, succeeds=False))
        self.assertIn("audit chain invalid", self.invoke("run", succeeds=False))

    def test_shared_state_and_duplicate_worker_are_denied(self):
        self.state.mkdir()
        self.state.chmod(0o755)
        self.assertIn("0700", self.invoke("list", succeeds=False))
        self.state.chmod(0o700)
        path = self.state / "worker.lock"
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn("başka bir yürütücü", self.invoke("run", succeeds=False))
        finally:
            os.close(fd)


    def test_emergency_stop_is_durable_and_resume_cannot_clear_it(self):
        ident = self.submit()
        self.approve(ident)
        self.assertTrue(self.invoke("pause")["paused"])
        stopped = self.invoke("emergency-stop")
        self.assertTrue(stopped["emergency_stopped"])
        self.assertTrue(stopped["effective_stopped"])
        self.assertTrue(self.invoke("emergency-stop")["emergency_stopped"])
        resumed = self.invoke("resume")
        self.assertFalse(resumed["paused"])
        self.assertTrue(resumed["emergency_stopped"])
        self.assertTrue(resumed["effective_stopped"])
        listed = self.invoke("list")
        self.assertTrue(listed["emergency_stopped"])
        self.assertEqual(listed["jobs"][0]["status"], "READY")
        result = self.invoke("run")
        self.assertEqual(result["reason"], "STOP_REQUESTED")
        self.assertEqual(result["results"], [])
        inspected = self.invoke("inspect", ident)
        self.assertEqual(inspected["attempts"], 0)
        self.assertIsNone(inspected["audit_event"])
        self.assertEqual(self.invoke("cancel", ident)["status"], "CANCELLED")

    def test_emergency_stop_on_empty_state_blocks_future_approved_jobs(self):
        self.assertTrue(self.invoke("emergency-stop")["effective_stopped"])
        self.assertFalse(self.invoke("list")["paused"])
        ident = self.submit()
        self.approve(ident)
        self.assertEqual(self.invoke("run")["reason"], "STOP_REQUESTED")
        self.assertEqual(self.invoke("inspect", ident)["status"], "READY")
