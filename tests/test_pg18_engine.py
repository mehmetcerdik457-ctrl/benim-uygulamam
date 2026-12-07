"""Real PostgreSQL 18; disposable CI database only. No production DSN."""
import concurrent.futures
import hashlib
import hmac
import os
import secrets
import time
import pytest
from omega_mvi.orchestration.pg18_engine import (Postgres18OrchestrationEngine,TaskPolicy,TaskStage,StageSpec,STAGES,approval_payload)

@pytest.fixture
def db():
    dsn=os.environ.get('OMEGA_PG18_TEST_DSN')
    if not dsn: pytest.skip('disposable PostgreSQL 18 unavailable')
    import psycopg
    with psycopg.connect(dsn) as c:
        assert c.info.server_version//10000==18
        assert c.execute('SELECT current_database(),current_user').fetchone()==('omega_task_test','omega_task_test_runtime')
    return dsn

@pytest.fixture
def setup(db):
    key=secrets.token_bytes(32)
    def make(stage):
        def run(cur,task):
            cur.execute('INSERT INTO omega_task_test_fixture.effects(task_id,stage) VALUES(%s,%s)',(task['task_id'],stage.value))
            return {'ok':True,'cost_minor_units':0}
        return run
    executors={s.value.lower():make(s) for s in STAGES}
    plan={s:StageSpec(s.value.lower(),0) for s in STAGES}
    return key,executors,plan

def bundle(engine,tid,key,nonce=None,expires=None):
    nonce=nonce or secrets.token_hex(16); expires=expires if expires is not None else int(time.time())+60
    return {'nonce':nonce,'expires':expires,'signature':hmac.new(key,approval_payload(engine.get_task(tid),nonce,expires),hashlib.sha256).hexdigest()}

def effects(db,tid):
    import psycopg
    with psycopg.connect(db) as c:
        return [r[0] for r in c.execute('SELECT stage FROM omega_task_test_fixture.effects WHERE task_id=%s ORDER BY id',(tid,))]

def test_approval_resume_and_persistence(db,setup):
    key,ex,plan=setup; e=Postgres18OrchestrationEngine(db,key,ex)
    tid=e.create_task('owner','synthetic audit',plan)
    assert e.advance_pipeline(tid)==TaskStage.HALTED_APPROVAL
    assert effects(db,tid)==['PLAN']
    restarted=Postgres18OrchestrationEngine(db,key,ex)
    assert restarted.advance_pipeline(tid,bundle(restarted,tid,key))==TaskStage.SUCCEEDED
    assert effects(db,tid)==['PLAN','APPLY','TEST','AUDIT']
    assert restarted.get_task(tid)['step_count']==4
    assert restarted.advance_pipeline(tid)==TaskStage.SUCCEEDED
    assert len(effects(db,tid))==4

def test_global_nonce_replay_and_expiration(db,setup):
    key,ex,plan=setup; e=Postgres18OrchestrationEngine(db,key,ex)
    t1=e.create_task('owner','one',plan); t2=e.create_task('owner','two',plan)
    nonce=secrets.token_hex(16)
    assert e.advance_pipeline(t1,bundle(e,t1,key,nonce))==TaskStage.SUCCEEDED
    assert e.advance_pipeline(t2,bundle(e,t2,key,nonce))==TaskStage.HALTED_APPROVAL
    assert e.advance_pipeline(t2,bundle(e,t2,key,expires=int(time.time())-1))==TaskStage.HALTED_APPROVAL
    assert effects(db,t2)==['PLAN']

def test_pre_execution_budget(db,setup):
    key,ex,plan=setup; plan[TaskStage.APPLY]=StageSpec('apply',101)
    e=Postgres18OrchestrationEngine(db,key,ex); tid=e.create_task('owner','bounded',plan,TaskPolicy(budget_minor_units=100))
    assert e.advance_pipeline(tid,bundle(e,tid,key))==TaskStage.FAILED
    assert effects(db,tid)==['PLAN']
    assert e.get_task(tid)['spent_minor_units']==0

def test_rollback_overcost_and_fresh_approval(db,setup):
    key,ex,plan=setup; original=ex['apply']
    def invalid(cur,t): original(cur,t); return {'ok':True,'cost_minor_units':1}
    ex['apply']=invalid; e=Postgres18OrchestrationEngine(db,key,ex)
    tid=e.create_task('owner','rollback',plan); a=bundle(e,tid,key)
    assert e.advance_pipeline(tid,a)==TaskStage.HALTED_APPROVAL
    assert effects(db,tid)==['PLAN']
    ex['apply']=original; e=Postgres18OrchestrationEngine(db,key,ex)
    assert e.advance_pipeline(tid,a)==TaskStage.HALTED_APPROVAL
    assert e.advance_pipeline(tid,bundle(e,tid,key))==TaskStage.SUCCEEDED
    assert effects(db,tid)==['PLAN','APPLY','TEST','AUDIT']

def test_concurrent_apply_once(db,setup):
    key,ex,plan=setup; e=Postgres18OrchestrationEngine(db,key,ex); tid=e.create_task('owner','race',plan)
    a=bundle(e,tid,key)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:e.advance_pipeline(tid,a),range(2)))
    assert all(x==TaskStage.SUCCEEDED for x in results)
    assert effects(db,tid)==['PLAN','APPLY','TEST','AUDIT']

def test_immutable_policy_and_append_only_acl(db,setup):
    import psycopg
    key,ex,plan=setup; e=Postgres18OrchestrationEngine(db,key,ex); tid=e.create_task('owner','acl',plan)
    for sql in ["UPDATE omega_task_runtime.tasks SET budget_minor_units=999 WHERE task_id=%s", "DELETE FROM omega_task_runtime.events WHERE task_id=%s", "DELETE FROM omega_task_runtime.nonces WHERE task_id=%s"]:
        with psycopg.connect(db) as c:
            with pytest.raises(psycopg.errors.InsufficientPrivilege): c.execute(sql,(tid,))
            c.rollback()
