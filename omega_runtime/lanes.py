"""Local single-owner V34 adapter; identities must be verified by the caller.
Only public fixture integrity checks are executable. No shell, network or LLM.
"""
import hmac
import json
import time
from threading import Event
from enum import Enum
from pathlib import Path
from omega_queue import Queue
from omega_pipeline import Pipeline, Reviewer
from omega_policy import PolicyEngine
from omega_atomic_worker import AtomicAuditedWorker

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

    def approve(self, principal, ident, *, expected_sha256=None):
        self._auth(principal)
        with self.queue.lock:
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
            return {
                **job,
                "lane": Lane.CODE_EXECUTION.value,
                "plan": {"operation": plan["operation"], "expected_sha256": plan["expected_sha256"]},
                "audit_event": receipt,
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
