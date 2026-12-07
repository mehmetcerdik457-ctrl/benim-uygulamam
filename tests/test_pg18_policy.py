import pytest
from omega_mvi.orchestration.pg18_engine import TaskPolicy, StageSpec, TaskStage, load_strict_hmac_secret, validate_plan

def test_missing_secret(monkeypatch):
    monkeypatch.delenv('OMEGA_OWNER_HMAC_SECRET', raising=False)
    with pytest.raises(RuntimeError): load_strict_hmac_secret()

def test_short_secret(monkeypatch):
    monkeypatch.setenv('OMEGA_OWNER_HMAC_SECRET', 'short')
    with pytest.raises(RuntimeError): load_strict_hmac_secret()

def test_approval_cannot_be_disabled():
    with pytest.raises(ValueError): TaskPolicy(require_signed_approval_for_apply=False)

@pytest.mark.parametrize('bad', [-1, True, 1.1, '1'])
def test_invalid_cost(bad):
    with pytest.raises(ValueError): StageSpec('local.test', bad)

def test_plan_requires_each_stage():
    with pytest.raises(ValueError): validate_plan({TaskStage.PLAN: StageSpec('local.plan', 0)})

def test_plan_binds_costs_and_ids():
    plan={stage: StageSpec('local.'+stage.value.lower(), 0) for stage in (TaskStage.PLAN,TaskStage.APPLY,TaskStage.TEST,TaskStage.AUDIT)}
    assert validate_plan(plan)['APPLY']=={'executor_id':'local.apply','max_cost_minor_units':0}
