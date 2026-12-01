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

    def close(self):
        self.queue.close()
