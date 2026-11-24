import sys
from pathlib import Path
import threading
import time
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from skills.contracts import SkillRequest, SkillResult
from skills.runner import SkillRunner
from skills.adapters.existing_search import ExistingSearchAdapters


def req(inv='call1', skill='observe_target', arguments=None, timeout=.2):
    arguments = arguments if arguments is not None else {'target': 'bottle'}
    return SkillRequest.create(task_id='task', invocation_id=inv, skill=skill,
        arguments=arguments, context_ref='context', policy_digest='policy', timeout_s=timeout)


def success(r, token):
    token.check()
    return SkillResult(r.task_id, r.invocation_id, 'TERMINAL', 'SUCCEEDED', cleanup_verified=True)


def test_duplicate_same_call_never_runs_twice():
    effects = []
    def adapter(r, token): effects.append(r.invocation_id); return success(r, token)
    runner = SkillRunner({'observe_target': adapter}, check_context=lambda _: None)
    r = req(); result = runner.execute(r)
    assert runner.execute(r) == result and effects == ['call1']
    with pytest.raises(AuthorityError): runner.execute(req(arguments={'target': 'apple'}))


def test_motion_not_granted_by_request_or_adapter_name():
    runner = SkillRunner({'navigate_to': success}, check_context=lambda _: None)
    r = req(skill='navigate_to', arguments={'x': 1, 'y': 2, 'yaw': 0, 'frame': 'map'})
    with pytest.raises(AuthorityError): runner.execute(r)


def test_timeout_keeps_single_worker_quarantined_until_cleanup():
    entered = threading.Event(); release = threading.Event()
    def adapter(r, token):
        entered.set(); release.wait(1)
        return SkillResult(r.task_id, r.invocation_id, 'TERMINAL', 'SUCCEEDED', cleanup_verified=True)
    runner = SkillRunner({'observe_target': adapter}, check_context=lambda _: None)
    try:
        result = runner.execute(req(timeout=.02))
        assert entered.is_set() and result.outcome == 'UNKNOWN' and result.cleanup_verified is None
        with pytest.raises(AuthorityError): runner.execute(req('call2'))
        release.set()
        assert runner.calls[('task', 'call1')]['done'].wait(1)
        assert runner.calls[('task', 'call1')]['result'].outcome == 'UNKNOWN'
        runner.reconcile('task', 'call1', cleanup_verified=True, stopped_verified=None)
    finally: release.set()


def test_context_changes_while_running_cannot_be_success():
    current = ['context']
    def check(value):
        if value != current[0]: raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')
    def adapter(r, token): current[0] = 'new'; return success(r, token)
    runner = SkillRunner({'observe_target': adapter}, check_context=check)
    result = runner.execute(req())
    assert result.outcome == 'UNKNOWN' and result.reason_code == 'LOCALIZATION_EPOCH_CHANGED'
    assert runner.active is not None


def test_wrong_result_identity_does_not_release_call():
    def adapter(r, token): return SkillResult('other', r.invocation_id, 'TERMINAL', 'SUCCEEDED', cleanup_verified=True)
    runner = SkillRunner({'observe_target': adapter}, check_context=lambda _: None)
    assert runner.execute(req()).outcome == 'UNKNOWN' and runner.active is not None


def test_cancel_calls_exact_invocation():
    runner = SkillRunner({'observe_target': success}, check_context=lambda _: None)
    with pytest.raises(AuthorityError): runner.cancel('other', 'call1')
    assert runner.execute(req()).outcome == 'SUCCEEDED'


def test_contract_rejects_shell_unknown_fields_nonfinite_and_mutable_args():
    for args in ({'target': 'bottle', 'shell': 'rm'}, {'target': 'unknown'}):
        with pytest.raises(ValueError): req(arguments=args)
    args = {'target': 'bottle'}; r = req(arguments=args)
    args['target'] = 'apple'; assert r.arguments['target'] == 'bottle'
    view = r.arguments; view['target'] = 'apple'; assert r.arguments['target'] == 'bottle'
    with pytest.raises(ValueError): req(skill='navigate_to', arguments={'x': float('nan'), 'y': 0, 'yaw': 0, 'frame': 'map'})


def test_existing_adapter_preserves_tuple_navigation_and_no_new_stop_claim():
    values = []
    class Existing:
        def navigate_to(self, pose): values.append(pose)
    adapter = ExistingSearchAdapters(Existing(), get_confirmation=lambda _: None,
        get_departure=lambda _: None, save_evidence=lambda *args: 'evidence1')
    r = req(skill='navigate_to', arguments={'x': 1, 'y': 2, 'yaw': .4, 'frame': 'map'})
    from skills.runner import CancellationToken
    result = adapter.dispatch(r, CancellationToken())
    assert values == [(1, 2, .4)] and result.cleanup_verified is None and result.stopped_verified is None


def test_photo_adapter_reports_failed_photo_separately_without_stop_claim():
    from dataclasses import dataclass
    from skills.visual_evidence import VisualEvidenceResult
    from skills.runner import CancellationToken
    @dataclass
    class Confirmation:
        task_id:str='task'
    class Existing:
        def save_visual_evidence(self,confirmation):return VisualEvidenceResult(None,'missing original')
    adapter=ExistingSearchAdapters(Existing(),get_confirmation=lambda _:Confirmation(),
        get_departure=lambda _:None,save_evidence=lambda *args:'evidence1')
    r=req(skill='save_visual_evidence',arguments={'confirmation_ref':'confirmation1'})
    result=adapter.dispatch(r,CancellationToken())
    assert result.outcome=='FAILED' and result.reason_code=='CAPTURE_FAILED'
    assert result.stopped_verified is None and result.cleanup_verified is None


def test_motion_terminal_without_independent_stop_evidence_holds_invocation():
    runner=SkillRunner({'navigate_to':success},check_context=lambda _:None,authorize_motion=lambda _:True)
    r=req(skill='navigate_to',arguments={'x':1,'y':2,'yaw':0,'frame':'map'})
    result=runner.execute(r)
    assert result.outcome=='SUCCEEDED' and result.stopped_verified is None
    assert runner.active==('task','call1')
    with pytest.raises(AuthorityError):runner.reconcile('task','call1',cleanup_verified=True,stopped_verified=None)
    runner.reconcile('task','call1',cleanup_verified=True,stopped_verified=True)
    assert runner.active is None


@pytest.mark.parametrize('stamp',[float('nan'),float('inf'),True,10**1000])
def test_invalid_clock_cannot_start_callback(stamp):
    effects=[]
    runner=SkillRunner({'observe_target':lambda *a:effects.append(a)},check_context=lambda _:None,clock=lambda:stamp)
    with pytest.raises(ValueError):runner.execute(req())
    assert not effects and runner.active is None


def test_frozen_injected_clock_still_has_bounded_wait_and_keeps_worker_quarantined():
    release=threading.Event()
    def adapter(r,t):release.wait(2);return success(r,t)
    runner=SkillRunner({'observe_target':adapter},check_context=lambda _:None,clock=lambda:10.)
    try:
        started=time.monotonic();result=runner.execute(req(timeout=.03))
        assert time.monotonic()-started<.3 and result.reason_code=='SKILL_DEADLINE_EXCEEDED'
        assert runner.active==('task','call1')
    finally:
        release.set();assert runner.calls[('task','call1')]['done'].wait(1)


def test_cancel_after_terminal_replays_original_terminal_result():
    runner=SkillRunner({'observe_target':success},check_context=lambda _:None)
    result=runner.execute(req())
    assert runner.cancel('task','call1')==result==runner.execute(req())


@pytest.mark.parametrize('schema',[True,0,2,'1'])
def test_unknown_or_bool_result_schema_rejected(schema):
    with pytest.raises(ValueError):SkillResult('task','call','TERMINAL','SUCCEEDED',schema_version=schema)


@pytest.mark.parametrize('schema',[True,False,2,'1'])
def test_unknown_or_bool_request_schema_cannot_bypass_dataclass_equality(schema):
    from dataclasses import replace
    with pytest.raises(ValueError):replace(req(),schema_version=schema)
