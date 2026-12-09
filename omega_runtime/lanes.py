"""Local single-owner V34 adapter; identities must be verified by the caller.
Only public fixture integrity checks are executable. No shell, network or LLM.
"""
import hashlib
import hmac
import json
import time
from secrets import token_hex
from threading import Event
from enum import Enum
from pathlib import Path
from omega_queue import Queue
from omega_pipeline import Pipeline, Reviewer
from omega_policy import PolicyEngine
from omega_atomic_worker import AtomicAuditedWorker
from omega_audit_chain import GENESIS, canonical

class Lane(str, Enum):
    CODE_EXECUTION='CODE_EXECUTION'
    DEEP_RESEARCH='DEEP_RESEARCH'
    INSPECTOR_AUDIT='INSPECTOR_AUDIT'

class Unavailable(RuntimeError):
    pass

class LaneCoordinator:
    def __init__(self, path, owner, *, stop_requested=None):
        if not isinstance(owner,str) or not owner or len(owner)>128:
            raise ValueError('explicit owner required')
        path=Path(path)
        if path.is_symlink() or not path.parent.is_dir():
            raise ValueError('dedicated local database path required')
        self.owner=owner
        self._stop_requested=Event()
        self._external_stop_requested = stop_requested
        self.queue=Queue(str(path))
        try:
            self._check_owners()
            self.pipeline=Pipeline(self.queue,PolicyEngine({owner}))
            self.worker=AtomicAuditedWorker(self.queue,clock=lambda:int(time.time()))
            self.queue.db.execute("""CREATE TABLE IF NOT EXISTS signed_lane_config_v1 (
                singleton INTEGER PRIMARY KEY CHECK (singleton=1),
                audience TEXT NOT NULL, owner_key BLOB NOT NULL, auditor_key BLOB NOT NULL)""")
            self.queue.db.execute("""CREATE TABLE IF NOT EXISTS signed_lane_nonces_v1 (
                nonce TEXT PRIMARY KEY, job_id TEXT NOT NULL UNIQUE,
                permit_sha256 TEXT NOT NULL, consumed_at INTEGER NOT NULL)""")
        except Exception:
            self.queue.close()
            raise

    def _check_owners(self):
        if self.queue.db.execute('SELECT 1 FROM jobs WHERE owner<>? LIMIT 1',(self.owner,)).fetchone():
            raise PermissionError('database is not dedicated to configured owner')

    def _auth(self, principal):
        if principal!=self.owner:
            raise PermissionError('owner required')

    def submit(self, principal, lane, idem, text):
        self._auth(principal)
        if lane!=Lane.CODE_EXECUTION:
            raise Unavailable('research adapter unavailable; inspector is result-only')
        if not isinstance(text,str):
            raise ValueError('public fixture text required')
        payload=json.dumps({'operation':'sha256_text','text':text},ensure_ascii=False,separators=(',',':'))
        if len(payload)>256:
            raise ValueError('V34 queue payload limit')
        result=self.pipeline.submit(self.owner,idem,payload,principal=principal)
        state=self.queue.status_for_owner(result['id'],self.owner)
        return {'id':result['id'],'lane':Lane.CODE_EXECUTION.value,'status':state['status']}

    def _signed_config(self):
        return self.queue.db.execute(
            "SELECT audience,owner_key,auditor_key FROM signed_lane_config_v1 WHERE singleton=1"
        ).fetchone()

    def configure_signed(self, principal, owner_key, auditor_key):
        """Enroll separate public keys on a fresh, dedicated local queue."""
        self._auth(principal)
        if (type(owner_key) is not bytes or type(auditor_key) is not bytes
                or len(owner_key) != 32 or len(auditor_key) != 32 or owner_key == auditor_key):
            raise ValueError("independent signing keys required")
        def enroll():
            current = self._signed_config()
            if current:
                if current[1:] != (owner_key, auditor_key):
                    raise ValueError("signed queue keys already configured")
                return {"audience": current[0], "mode": "SIGNED_LOCAL"}
            if self.queue.db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                raise ValueError("configure signed mode on a dedicated empty queue")
            audience = token_hex(24)
            self.queue.db.execute("INSERT INTO signed_lane_config_v1 VALUES (1,?,?,?)",
                                  (audience, owner_key, auditor_key))
            return {"audience": audience, "mode": "SIGNED_LOCAL"}
        return self.queue._tx(enroll)

    def run_signed(self, principal, permit, signatures):
        """Verify permit and commit nonce, exact job result and audit event together."""
        self._auth(principal)
        from omega_runtime.local_execution_claim import ClaimError, signed_bytes, validate_execution_permit
        permit = permit.copy() if type(permit) is dict else permit
        signatures = signatures.copy() if type(signatures) is dict else signatures
        with self.queue.lock:
            config = self._signed_config()
        if config is None:
            raise ClaimError("signed local queue not configured")
        issued, expires = validate_execution_permit(permit, signatures, config[0], config[1:])
        def dispatch():
            if self._stopped():
                raise ClaimError("signed local queue paused")
            self._check_owners()
            now = int(time.time())
            if not issued <= now < expires:
                raise ClaimError("execution permit expired or not yet valid")
            db = self.queue.db
            ident, nonce = permit["task"], permit["nonce"]
            if db.execute("SELECT 1 FROM signed_lane_nonces_v1 WHERE nonce=?", (nonce,)).fetchone():
                raise ClaimError("execution nonce already consumed")
            state = self.queue.status_for_owner(ident, self.owner)
            if state["status"] != "WAITING_APPROVAL":
                raise ClaimError("signed job is not awaiting approval")
            plan = self._verified_plan(ident)
            if plan["operation"] != "sha256_text" or not hmac.compare_digest(
                    plan["expected_sha256"], permit["plan_sha256"]):
                raise ClaimError("execution plan does not match signed permit")
            if not self.worker.verify():
                raise RuntimeError("audit chain invalid")
            payload = json.loads(db.execute("SELECT payload FROM jobs WHERE id=?", (ident,)).fetchone()[0])
            digest = hashlib.sha256(payload["text"].encode("utf-8")).hexdigest()
            if not hmac.compare_digest(digest, plan["expected_sha256"]):
                raise ClaimError("execution payload does not match plan")
            if self._stopped():
                raise ClaimError("signed local queue paused")
            if db.execute("""UPDATE jobs SET status='DONE',attempts=attempts+1
                      WHERE id=? AND owner=? AND status='WAITING_APPROVAL'""",
                      (ident, self.owner)).rowcount != 1:
                raise ClaimError("signed job no longer available")
            db.execute("INSERT INTO signed_lane_nonces_v1 VALUES (?,?,?,?)",
                       (nonce,ident,hashlib.sha256(signed_bytes(permit,"audit")).hexdigest(),now))
            previous = db.execute("SELECT seq,event_hash FROM atomic_audit_events ORDER BY seq DESC LIMIT 1").fetchone()
            seq, prior = (previous[0]+1, previous[1]) if previous else (1,GENESIS)
            body = {"seq":seq,"ts":now,"job_id":ident,"status":"DONE","prev_hash":prior}
            event = hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()
            db.execute("INSERT INTO atomic_audit_events VALUES (?,?,?,?,?,?)",
                       (seq,now,ident,"DONE",prior,event))
            result = {"id":ident,"status":"DONE","sha256":digest,"audit_event_sha256":event}
            review = Reviewer().review(plan,result,self.queue)
            if not review["accepted"]:
                raise ClaimError("local reviewer rejected the result")
            return {**result,"review":review,"review_lane":Lane.INSPECTOR_AUDIT.value,
                    "independent_acceptance":False}
        return self.queue._tx(dispatch)

    def approve(self, principal, ident, *, expected_sha256=None):
        self._auth(principal)
        with self.queue.lock:
            if self._signed_config() is not None:
                raise PermissionError("signed permit required for this queue")
            self.queue.status_for_owner(ident,self.owner)
            plan = self._verified_plan(ident)
            if expected_sha256 is not None and not hmac.compare_digest(
                plan["expected_sha256"], expected_sha256
            ):
                raise ValueError("reviewed plan digest does not match")
            self.queue.approve(ident,self.owner)

    def cancel(self, principal, ident):
        self._auth(principal)
        self.queue.cancel(ident,self.owner)

    def describe(self, principal, ident):
        self._auth(principal)
        with self.queue.lock:
            job = self.queue.status_for_owner(ident, self.owner)
            plan = self._verified_plan(ident)
            event = self.queue.db.execute(
                "SELECT seq, ts, status, event_hash FROM atomic_audit_events WHERE job_id=? ORDER BY seq DESC LIMIT 1",
                (ident,),
            ).fetchone()
            receipt = None
            if event:
                if not self.worker.verify() or event[2] != job["status"]:
                    raise RuntimeError("audit chain invalid")
                receipt = dict(zip(("sequence", "timestamp", "status", "sha256"), event))
            permit = self.queue.db.execute(
                "SELECT permit_sha256,consumed_at FROM signed_lane_nonces_v1 WHERE job_id=?", (ident,)
            ).fetchone()
            return {
                **job,
                "lane": Lane.CODE_EXECUTION.value,
                "plan": {"operation": plan["operation"], "expected_sha256": plan["expected_sha256"]},
                "audit_event": receipt,
                **({"signed_execution": {"permit_sha256":permit[0],"consumed_at":permit[1]}} if permit else {}),
                "independent_acceptance": False,
            }

    def list_jobs(self, principal, *, limit=20, after=None):
        self._auth(principal)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid page size")
        with self.queue.lock:
            position = 0
            if after is not None:
                cursor = self.queue.db.execute(
                    "SELECT rowid FROM jobs WHERE owner=? AND id=?", (self.owner, after)
                ).fetchone()
                if cursor is None:
                    raise KeyError("job not found")
                position = cursor[0]
            rows = self.queue.db.execute(
                "SELECT id, status, attempts FROM jobs WHERE owner=? AND rowid>? ORDER BY rowid LIMIT ?",
                (self.owner, position, limit + 1),
            ).fetchall()
            jobs = [dict(zip(("id", "status", "attempts"), row)) for row in rows[:limit]]
        return {"jobs": jobs, "next_after": jobs[-1]["id"] if len(rows) > limit else None}

    def _stopped(self):
        return self._stop_requested.is_set() or (
            self._external_stop_requested is not None and self._external_stop_requested()
        )

    def _verified_plan(self, ident):
        plan = self.queue.verified_plan(ident)
        (payload,) = self.queue.db.execute(
            "SELECT payload FROM jobs WHERE id=? AND owner=?", (ident, self.owner)
        ).fetchone()
        if plan != self.pipeline.planner.plan(payload):
            raise ValueError("stored plan does not match its payload")
        return plan

    def run_one(self, principal):
        self._auth(principal)
        with self.queue.lock:
            if self._signed_config() is not None:
                raise PermissionError("signed permit required for this queue")
            if self._stopped():
                return None
            self._check_owners()
            for (ident,) in self.queue.db.execute("SELECT id FROM jobs WHERE status='READY'"):
                self._verified_plan(ident)
            result=self.worker.process_one()
            if result is None:
                return None
            plan=self._verified_plan(result['id'])
            review=Reviewer().review(plan,result,self.queue)
            return {**result,'review':review,'review_lane':Lane.INSPECTOR_AUDIT.value,
                    'independent_acceptance':False}

    def request_stop(self, principal):
        """Latch a process-local cooperative stop; already running work may finish."""
        self._auth(principal)
        self._stop_requested.set()

    def run_batch(self, principal, *, max_steps, max_seconds):
        """Bound local approved fixture dispatches; no retries or external actions."""
        self._auth(principal)
        if type(max_steps) is not int or not 1<=max_steps<=32:
            raise ValueError('invalid step budget')
        if type(max_seconds) not in (int,float) or not 0<=max_seconds<=30:
            raise ValueError('invalid time budget')
        deadline=time.monotonic()+max_seconds
        results=[]
        reason='STEP_BUDGET'
        for _ in range(max_steps):
            # Check after acquiring the existing queue lock, not before a wait.
            # run_one uses the same reentrant lock and existing audit checks.
            with self.queue.lock:
                if self._stopped():
                    reason='STOP_REQUESTED'
                    break
                if time.monotonic()>=deadline:
                    reason='TIME_BUDGET'
                    break
                result=self.run_one(principal)
                if result is None:
                    reason='STOP_REQUESTED' if self._stopped() else 'QUEUE_EMPTY'
                    break
                results.append(result)
        return {'reason':reason,'results':results,'independent_acceptance':False}

    def close(self):
        self.queue.close()
