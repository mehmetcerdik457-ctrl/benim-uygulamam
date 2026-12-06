"""Local single-owner V34 adapter; identities must be verified by the caller.
Only public fixture integrity checks are executable. No shell, network or LLM.
"""
import json
import time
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

class _DispatchGuard:
    """Check durable control inside the existing worker write transaction."""
    def __init__(self, queue, stopped):
        self.db=queue.db
        self.lock=queue.lock
        self._queue=queue
        self._stopped=stopped

    def _tx(self, operation):
        # Queue._tx uses BEGIN IMMEDIATE. A committed stop cannot race the
        # subsequent job transition, even from another coordinator connection.
        return self._queue._tx(lambda: None if self._stopped() else operation())


class LaneCoordinator:
    def __init__(self, path, owner):
        if not isinstance(owner,str) or not owner or len(owner)>128:
            raise ValueError('explicit owner required')
        path=Path(path)
        if path.is_symlink() or not path.parent.is_dir():
            raise ValueError('dedicated local database path required')
        self.owner=owner
        self.queue=Queue(str(path))
        try:
            self.queue._tx(self._initialize_control)
            self.pipeline=Pipeline(self.queue,PolicyEngine({owner}))
            self.worker=AtomicAuditedWorker(_DispatchGuard(self.queue,self._is_stopped),
                                            clock=lambda:int(time.time()))
        except Exception:
            self.queue.close()
            raise

    def _check_owners(self):
        if self.queue.db.execute('SELECT 1 FROM jobs WHERE owner<>? LIMIT 1',(self.owner,)).fetchone():
            raise PermissionError('database is not dedicated to configured owner')

    def _initialize_control(self):
        self._check_owners()
        self.queue.db.execute("""CREATE TABLE IF NOT EXISTS omega_lane_control (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            owner TEXT NOT NULL,
            stopped INTEGER NOT NULL CHECK(stopped IN (0,1))
        )""")
        self.queue.db.execute("INSERT INTO omega_lane_control VALUES (1,?,0) "
                              "ON CONFLICT(singleton) DO NOTHING",(self.owner,))
        self._is_stopped()

    def _is_stopped(self):
        row=self.queue.db.execute(
            "SELECT owner,stopped FROM omega_lane_control WHERE singleton=1").fetchone()
        if row is None or row[1] not in (0,1):
            raise RuntimeError('invalid durable lane control')
        if row[0]!=self.owner:
            raise PermissionError('database control belongs to another owner')
        return bool(row[1])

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

    def approve(self, principal, ident):
        self._auth(principal)
        self.queue.status_for_owner(ident,self.owner)
        self.queue.verified_plan(ident)
        self.queue.approve(ident,self.owner)

    def cancel(self, principal, ident):
        self._auth(principal)
        self.queue.cancel(ident,self.owner)

    def run_one(self, principal):
        self._auth(principal)
        with self.queue.lock:
            if self._is_stopped():
                return None
            self._check_owners()
            for (ident,) in self.queue.db.execute("SELECT id FROM jobs WHERE status='READY'"):
                self.queue.verified_plan(ident)
            result=self.worker.process_one()
            if result is None:
                return None
            plan=self.queue.verified_plan(result['id'])
            review=Reviewer().review(plan,result,self.queue)
            return {**result,'review':review,'review_lane':Lane.INSPECTOR_AUDIT.value,
                    'independent_acceptance':False}

    def request_stop(self, principal):
        """Persist cooperative stop; a running write transaction may finish first."""
        self._auth(principal)
        def stop():
            self._is_stopped()
            self.queue.db.execute("UPDATE omega_lane_control SET stopped=1 WHERE singleton=1")
        self.queue._tx(stop)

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
                if self._is_stopped():
                    reason='STOP_REQUESTED'
                    break
                if time.monotonic()>=deadline:
                    reason='TIME_BUDGET'
                    break
                result=self.run_one(principal)
                if result is None:
                    reason='STOP_REQUESTED' if self._is_stopped() else 'QUEUE_EMPTY'
                    break
                results.append(result)
        return {'reason':reason,'results':results,'independent_acceptance':False}

    def close(self):
        self.queue.close()
