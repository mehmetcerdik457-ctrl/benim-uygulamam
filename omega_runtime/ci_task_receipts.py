"""Run public fixture tasks through the existing V34 operator; emit actual receipts."""
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory(prefix="omega-receipts-") as tmp:
        state = Path(tmp) / "state"
        def invoke(*args, data=None):
            p = subprocess.run(["sh", str(ROOT / "scripts/omega-task.sh"),
                                "--state-dir", str(state), *args],
                               input=data, capture_output=True, text=True,
                               cwd=ROOT, timeout=15, check=True)
            return json.loads(p.stdout)
        fixtures = {"source_integrity": "OMEGA public source fixture",
                    "routing_integrity": "Grok routing public fixture",
                    "operator_integrity": "V34 operator public fixture"}
        ids = {}
        for name, data in fixtures.items():
            task = invoke("submit", "--idempotency-key", name, data=data)
            assert task["status"] == "WAITING_APPROVAL"
            assert invoke("submit", "--idempotency-key", name, data=data)["id"] == task["id"]
            ids[name] = task["id"]
        assert len(set(ids.values())) == len(fixtures)
        assert invoke("run")["reason"] == "QUEUE_EMPTY"
        for name, ident in ids.items():
            digest = hashlib.sha256(fixtures[name].encode()).hexdigest()
            assert invoke("inspect", ident)["plan"]["expected_sha256"] == digest
            assert invoke("approve", ident, "--expected-sha256", digest)["status"] == "READY"
        invoke("pause")
        assert invoke("run")["reason"] == "STOP_REQUESTED"
        invoke("resume")
        report = invoke("run", "--max-steps", "3", "--max-seconds", "10")
        assert len(report["results"]) == 3
        receipts = []
        for name, ident in ids.items():
            result = next(x for x in report["results"] if x["id"] == ident)
            observed = invoke("inspect", ident)
            assert observed["status"] == "DONE" and observed["attempts"] == 1
            assert observed["audit_event"]["status"] == "DONE"
            assert result["sha256"] == hashlib.sha256(fixtures[name].encode()).hexdigest()
            assert result["review"]["accepted"] and not observed["independent_acceptance"]
            receipts.append({"fixture": name, "job_id": ident, "status": observed["status"],
                             "attempts": observed["attempts"], "result_sha256": result["sha256"],
                             "audit_event": observed["audit_event"]})
        assert invoke("run")["reason"] == "QUEUE_EMPTY"
        proof = {"schema": "omega.v34.fixture-receipts.v1",
                 "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                 "github_run_id": os.getenv("GITHUB_RUN_ID"),
                 "execution_scope": "local public fixture SHA256 only",
                 "remote_agent_executed": False, "independent_acceptance": False,
                 "receipts": receipts}
        out = ROOT / "v34_runtime_candidate" / "fixture_task_receipts.json"
        out.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(proof))

if __name__ == "__main__":
    main()
