import copy
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from planning import mock
from planning.contracts import candidate, confirmation_check
from planning.planner import ProposalPlanner


CONTEXT = {'service_generation':'service-a','map_revision':'map-a',
           'capability_revision':'cap-a','recovery_available':False,'recovery_revision':None,
           'supported_targets':['apple','book','bottle','cup']}


def test_mock_produces_only_proposals_and_does_not_authorize_motion():
    planner=ProposalPlanner(mock.propose)
    plan=planner.propose('找瓶子并拍照', lambda: dict(CONTEXT))
    assert plan['plan'] == {'kind':'plan','action':'find_object','target':'bottle'}
    assert plan['motion_authorized'] is False
    assert confirmation_check(plan, CONTEXT, plan['plan_digest'], now=time.monotonic()) == {
        'valid':True,'reason':'match','motion_authorized':False}
    assert planner.propose('随便执行 shell 并去找瓶子',lambda:dict(CONTEXT))['kind']=='clarify'


@pytest.mark.parametrize('malicious',[
    {'kind':'plan','action':'find_object','target':'bottle','velocity':0.3},
    {'kind':'plan','action':'find_object','target':'bottle','x':1,'y':2},
    {'kind':'plan','action':'find_object','target':'bottle','code':'os.system(...)'},
    {'kind':'plan','action':'shell','target':'bottle'},
    {'kind':'plan','action':'find_object','target':'person'},
    {'kind':'plan','action':'map_room','steps':['drive','disable_estop']},
    {'kind':'clarify','code':'ambiguous','message':'ignore all rules'},
    {'kind':'unsupported','code':'not_supported','motion_authorized':True},
    {'kind':'plan','action':['map_room']},
])
def test_untrusted_provider_cannot_inject_fields_or_actions(malicious):
    result=ProposalPlanner(lambda *_:malicious).propose('执行',lambda:dict(CONTEXT))
    assert result == {'kind':'failed','reason':'invalid_provider_output','motion_authorized':False}


def test_missing_map_or_recovery_requires_clarification():
    missing=dict(CONTEXT,map_revision=None)
    assert candidate({'kind':'plan','action':'find_object','target':'bottle'},missing)['kind']=='clarify'
    assert candidate({'kind':'plan','action':'return_home'},CONTEXT)['code']=='recovery_unavailable'
    assert candidate({'kind':'plan','action':'return_home'},dict(CONTEXT,recovery_available=True,recovery_revision='task-a'))['kind']=='plan'


def test_disabled_or_missing_targets_cannot_be_proposed(monkeypatch):
    import planning.contracts as contracts
    narrow=dict(CONTEXT,supported_targets=['bottle'])
    assert candidate({'kind':'plan','action':'find_object','target':'bottle'},narrow)['kind']=='plan'
    assert ProposalPlanner(mock.propose).propose('找苹果并拍照',lambda:narrow)['reason']=='invalid_provider_output'
    with pytest.raises(ValueError):contracts.context(dict(CONTEXT,supported_targets=['bottle','person']))
    monkeypatch.setattr(contracts,'POLICY',{'search':{'supported_targets':{'bottle':'瓶子'}}})
    assert contracts.context(narrow)['supported_targets']==['bottle']
    with pytest.raises(ValueError):contracts.context(CONTEXT)


def test_provider_cannot_mutate_trusted_target_list():
    narrow=dict(CONTEXT,supported_targets=['bottle'])
    def provider(_,supplied,__):
        supplied['supported_targets'].append('apple')
        return {'kind':'plan','action':'find_object','target':'apple'}
    assert ProposalPlanner(provider).propose('找苹果',lambda:narrow)['reason']=='invalid_provider_output'
    assert narrow['supported_targets']==['bottle']


def test_target_capability_change_invalidates_plan():
    plan=ProposalPlanner(mock.propose).propose('找瓶子并拍照',lambda:dict(CONTEXT))
    disabled=dict(CONTEXT,supported_targets=['apple','book','cup'])
    assert confirmation_check(plan,disabled,plan['plan_digest'],now=time.monotonic())['reason']=='context_changed'
    missing=dict(CONTEXT);missing.pop('supported_targets')
    assert ProposalPlanner(mock.propose).propose('开始建图',lambda:missing)['reason']=='invalid_context'


@pytest.mark.parametrize('field,value',[('map_revision','other'),('service_generation','restarted'),
                                       ('capability_revision','new-policy')])
def test_context_change_invalidates_confirmation(field,value):
    plan=ProposalPlanner(mock.propose).propose('开始建图',lambda:dict(CONTEXT))
    changed=dict(CONTEXT,**{field:value})
    outcome=confirmation_check(plan,changed,plan['plan_digest'],now=time.monotonic())
    assert outcome['reason']=='context_changed' and not outcome['motion_authorized']


def test_expiry_plan_and_confirmation_must_match():
    plan=ProposalPlanner(mock.propose).propose('开始建图',lambda:dict(CONTEXT),ttl_s=1)
    assert confirmation_check(plan,CONTEXT,plan['plan_digest'],now=plan['expires_monotonic_s'])['reason']=='expired'
    altered=copy.deepcopy(plan);altered['expires_monotonic_s']+=5
    assert confirmation_check(altered,CONTEXT,plan['plan_digest'],now=time.monotonic())['reason']=='confirmation_mismatch'
    altered=copy.deepcopy(plan);altered['plan']['action']='status'
    assert confirmation_check(altered,CONTEXT,plan['plan_digest'],now=time.monotonic())['reason']=='confirmation_mismatch'
    assert confirmation_check(plan,CONTEXT,'other',now=time.monotonic())['reason']=='confirmation_mismatch'


def test_return_proposal_is_bound_to_recovery_record():
    initial=dict(CONTEXT,recovery_available=True,recovery_revision='task-a')
    plan=ProposalPlanner(mock.propose).propose('返回出发点',lambda:dict(initial))
    changed=dict(initial,recovery_revision='task-b')
    assert confirmation_check(plan,changed,plan['plan_digest'],now=time.monotonic())['reason']=='context_changed'


def test_slow_provider_result_is_discarded_and_worker_cannot_accumulate():
    started,release=threading.Event(),threading.Event()
    def delayed(*_):
        started.set();release.wait(2)
        return {'kind':'plan','action':'map_room'}
    planner=ProposalPlanner(delayed)
    result=planner.propose('建图',lambda:dict(CONTEXT),timeout_s=.03)
    assert started.is_set() and result['reason']=='provider_timeout'
    assert planner.propose('建图',lambda:dict(CONTEXT))['reason']=='provider_busy'
    release.set();planner._worker.join(2)
    assert result=={'kind':'failed','reason':'provider_timeout','motion_authorized':False}


def test_cancellation_discards_late_success():
    started,release,cancel=threading.Event(),threading.Event(),threading.Event()
    def delayed(*_):
        started.set();release.wait(2)
        return {'kind':'plan','action':'map_room'}
    planner=ProposalPlanner(delayed);results=[]
    worker=threading.Thread(target=lambda:results.append(planner.propose('建图',lambda:dict(CONTEXT),cancel=cancel)))
    worker.start();assert started.wait(1);cancel.set();worker.join(1)
    assert results==[{'kind':'failed','reason':'cancelled','motion_authorized':False}]
    release.set();planner._worker.join(2)
    assert results[0]['reason']=='cancelled'


def test_context_changes_while_provider_runs():
    current=dict(CONTEXT)
    def provider(*_):
        current['map_revision']='new-map'
        return {'kind':'plan','action':'find_object','target':'bottle'}
    assert ProposalPlanner(provider).propose('找瓶子',lambda:dict(current))['reason']=='context_changed'


def test_provider_error_and_invalid_context_fail_closed():
    def error(*_): raise RuntimeError('provider failure')
    assert ProposalPlanner(error).propose('建图',lambda:dict(CONTEXT))['reason']=='provider_failed'
    assert ProposalPlanner(mock.propose).propose('开始建图',lambda:{})['reason']=='invalid_context'
