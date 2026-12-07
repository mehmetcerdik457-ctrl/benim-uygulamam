"""Local PostgreSQL 18 transaction-only task candidate. Never calls providers.
Executors are trusted, pre-registered internal functions: SQL on the supplied
cursor only, no commit, network, subprocess, or irreversible side effects.
No production admission or HTTP authorization is implied.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from enum import Enum

class TaskStage(str, Enum):
    PENDING='PENDING'; PLAN='PLAN'; APPLY='APPLY'; TEST='TEST'; AUDIT='AUDIT'
    SUCCEEDED='SUCCEEDED'; FAILED='FAILED'; HALTED_APPROVAL='HALTED_APPROVAL'

STAGES=(TaskStage.PLAN, TaskStage.APPLY, TaskStage.TEST, TaskStage.AUDIT)
NEXT={TaskStage.PENDING:TaskStage.PLAN, TaskStage.PLAN:TaskStage.APPLY,
      TaskStage.HALTED_APPROVAL:TaskStage.APPLY, TaskStage.APPLY:TaskStage.TEST,
      TaskStage.TEST:TaskStage.AUDIT, TaskStage.AUDIT:TaskStage.SUCCEEDED}

def _uint(x, cap=10**12):
    if type(x) is not int or not 0 <= x <= cap: raise ValueError('invalid bounded integer')
    return x

@dataclass(frozen=True)
class TaskPolicy:
    max_steps: int=4
    max_retries: int=2
    budget_minor_units: int=0
    require_signed_approval_for_apply: bool=True
    def __post_init__(self):
        if self.require_signed_approval_for_apply is not True: raise ValueError('approval mandatory')
        if not 1 <= _uint(self.max_steps,4) <= 4: raise ValueError('step limit')
        _uint(self.max_retries,5); _uint(self.budget_minor_units)

@dataclass(frozen=True)
class StageSpec:
    executor_id: str
    max_cost_minor_units: int
    def __post_init__(self):
        if not isinstance(self.executor_id,str) or not re.fullmatch(r'[a-z][a-z0-9_.-]{0,79}',self.executor_id): raise ValueError('invalid executor id')
        _uint(self.max_cost_minor_units)

def load_strict_hmac_secret(env_var='OMEGA_OWNER_HMAC_SECRET'):
    raw=os.environ.get(env_var,'').encode('utf-8')
    if len(raw)<32 or not raw.strip(): raise RuntimeError('FAIL-CLOSED: secret >= 32 bytes required')
    return raw

def validate_plan(plan):
    if set(plan)!=set(STAGES) or not all(isinstance(v,StageSpec) for v in plan.values()): raise ValueError('complete stage plan required')
    return {s.value:{'executor_id':plan[s].executor_id,'max_cost_minor_units':plan[s].max_cost_minor_units} for s in STAGES}

def _canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()

def approval_payload(task,nonce,expires):
    """Offline owner signs exactly the persisted task, plan, limits and expiry."""
    return _canonical({'domain':'OMEGA-PG18-APPLY-V1','task_id':str(task['task_id']),
        'owner_id':task['owner_id'],'goal':task['goal'],'plan':task['plan'],
        'max_steps':task['max_steps'],'max_retries':task['max_retries'],
        'budget_minor_units':task['budget_minor_units'],'nonce':nonce,'expires':expires})

class Postgres18OrchestrationEngine:
    def __init__(self,pg_dsn,owner_hmac_secret,executors):
        if not isinstance(pg_dsn,str) or not pg_dsn.startswith(('postgresql://','postgres://')): raise ValueError('explicit PostgreSQL DSN required')
        if not isinstance(owner_hmac_secret,bytes) or len(owner_hmac_secret)<32 or not owner_hmac_secret.strip(): raise ValueError('owner secret >= 32 bytes required')
        self._dsn=pg_dsn; self._secret=owner_hmac_secret; self._executors=dict(executors)
        if not all(callable(f) for f in self._executors.values()): raise ValueError('invalid executor')
    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        conn=psycopg.connect(self._dsn,row_factory=dict_row,connect_timeout=5,
            options='-c statement_timeout=5000 -c lock_timeout=3000 -c idle_in_transaction_session_timeout=10000 -c search_path=pg_catalog')
        try:
            if conn.info.server_version//10000!=18: raise RuntimeError('PostgreSQL 18 required')
            row=conn.execute("""SELECT NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolbypassrls AND NOT rolreplication
              AND pg_has_role(current_user,'omega_task_service','USAGE')
              AND NOT has_schema_privilege(current_user,'omega_task_runtime','CREATE')
              AND NOT has_table_privilege(current_user,'omega_task_runtime.events','UPDATE,DELETE,TRUNCATE')
              AND NOT has_table_privilege(current_user,'omega_task_runtime.nonces','UPDATE,DELETE,TRUNCATE')
              AND NOT has_table_privilege(current_user,'omega_task_runtime.tasks','DELETE,TRUNCATE') AS allowed
              FROM pg_roles WHERE rolname=current_user""").fetchone()
            if not row or row['allowed'] is not True: raise RuntimeError('database role denied')
            return conn
        except BaseException:
            conn.close(); raise
    def create_task(self,owner_id,goal,plan,policy=None):
        from psycopg.types.json import Jsonb
        policy=policy or TaskPolicy(); spec=validate_plan(plan)
        if not isinstance(owner_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',owner_id): raise ValueError('invalid owner')
        if not isinstance(goal,str) or not goal.strip() or len(goal)>4096: raise ValueError('invalid goal')
        if any(s['executor_id'] not in self._executors for s in spec.values()): raise ValueError('unknown executor')
        tid=uuid.uuid4()
        with self._connect() as conn:
            cur=conn.cursor(); cur.execute('''INSERT INTO omega_task_runtime.tasks(task_id,owner_id,goal,plan,max_steps,max_retries,budget_minor_units) VALUES(%s,%s,%s,%s,%s,%s,%s)''',(tid,owner_id,goal,Jsonb(spec),policy.max_steps,policy.max_retries,policy.budget_minor_units))
            self._event(cur,tid,'NONE','PENDING','CREATED')
        return str(tid)
    def get_task(self,task_id):
        with self._connect() as conn:
            row=conn.execute('SELECT * FROM omega_task_runtime.tasks WHERE task_id=%s',(uuid.UUID(task_id),)).fetchone()
            if row is None: raise KeyError('task missing')
            return row
    def _event(self,cur,tid,src,dst,outcome):
        cur.execute('INSERT INTO omega_task_runtime.events(task_id,from_stage,to_stage,outcome) VALUES(%s,%s,%s,%s)',(tid,src,dst,outcome))
    def _transition(self,cur,task,dst,outcome,steps=None,retries=None,spent=None):
        cur.execute('''UPDATE omega_task_runtime.tasks SET stage=%s,step_count=%s,retry_count=%s,spent_minor_units=%s,updated_at=now() WHERE task_id=%s''',
            (dst.value,task['step_count'] if steps is None else steps,task['retry_count'] if retries is None else retries,task['spent_minor_units'] if spent is None else spent,task['task_id']))
        self._event(cur,task['task_id'],task['stage'],dst.value,outcome)
    def _approve(self,cur,task,bundle):
        if not isinstance(bundle,dict) or set(bundle)!={'nonce','signature','expires'}: return False
        nonce,signature,expires=(bundle[k] for k in ('nonce','signature','expires'))
        if not isinstance(nonce,str) or not re.fullmatch(r'[a-f0-9]{32,64}',nonce): return False
        if not isinstance(signature,str) or not re.fullmatch(r'[a-f0-9]{64}',signature): return False
        now=int(time.time())
        if type(expires) is not int or not now<=expires<=now+120: return False
        expected=hmac.new(self._secret,approval_payload(task,nonce,expires),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected,signature): return False
        cur.execute('INSERT INTO omega_task_runtime.nonces(nonce,task_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING nonce',(nonce,task['task_id']))
        return cur.fetchone() is not None
    def advance_pipeline(self,task_id_str,approval_bundle=None):
        tid=uuid.UUID(task_id_str)
        while True:
            with self._connect() as conn:
                cur=conn.cursor(); cur.execute('SELECT * FROM omega_task_runtime.tasks WHERE task_id=%s FOR UPDATE',(tid,)); task=cur.fetchone()
                if task is None: raise KeyError('task missing')
                src=TaskStage(task['stage'])
                if src in (TaskStage.SUCCEEDED,TaskStage.FAILED): return src
                dst=NEXT[src]
                if dst==TaskStage.SUCCEEDED:
                    self._transition(cur,task,dst,'COMPLETED'); return dst
                if task['step_count']>=task['max_steps']:
                    self._transition(cur,task,TaskStage.FAILED,'STEP_LIMIT'); return TaskStage.FAILED
                spec=task['plan'][dst.value]; cap=spec['max_cost_minor_units']
                if task['spent_minor_units']+cap>task['budget_minor_units']:
                    self._transition(cur,task,TaskStage.FAILED,'PRE_EXECUTION_BUDGET_EXCEEDED'); return TaskStage.FAILED
                fn=self._executors.get(spec['executor_id'])
                if fn is None:
                    self._transition(cur,task,TaskStage.FAILED,'MISSING_EXECUTOR'); return TaskStage.FAILED
                if dst==TaskStage.APPLY:
                    if not self._approve(cur,task,approval_bundle):
                        self._transition(cur,task,TaskStage.HALTED_APPROVAL,'APPROVAL_REQUIRED_OR_INVALID'); return TaskStage.HALTED_APPROVAL
                    approval_bundle=None
                try:
                    # Nested transaction is a savepoint. Invalid or failed SQL effects roll back.
                    with conn.transaction():
                        result=fn(cur,dict(task))
                        if not isinstance(result,dict) or result.get('ok') is not True or 'cost_minor_units' not in result: raise ValueError('executor did not prove success')
                        actual=_uint(result['cost_minor_units'])
                        if actual>cap: raise ValueError('executor exceeded declared bound')
                except Exception:
                    retries=task['retry_count']+1
                    stop=TaskStage.FAILED if retries>task['max_retries'] else (TaskStage.HALTED_APPROVAL if dst==TaskStage.APPLY else src)
                    self._transition(cur,task,stop,'EXECUTOR_FAILED_ROLLED_BACK',retries=retries); return stop
                self._transition(cur,task,dst,'STAGE_OK',steps=task['step_count']+1,retries=0,spent=task['spent_minor_units']+actual)
