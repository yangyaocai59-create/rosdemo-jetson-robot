import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from skills.async_runner import SkillBusy, SkillRunner
from skills.search_adapter import SearchSkills,make_search_skills


def request(invocation='i', deadline=None):
    return {'schema_version': 1, 'task_id': 't', 'skill_id': 'navigate_to',
            'invocation_id': invocation, 'map_revision': 'm',
            'deadline': deadline or time.monotonic() + 3,
            'typed_parameters': {'frame_id': 'map', 'pose': [1, 2, 0]}}


def result(req, outcome='succeeded'):
    return {'schema_version': 1, 'task_id': req['task_id'], 'skill_id': req['skill_id'],
            'invocation_id': req['invocation_id'], 'outcome': outcome,
            'code': 'DONE', 'reason': None, 'evidence': {}, 'artifacts': [],
            'returned': None, 'stopped_verified': None}


def test_cancel_is_cooperative_and_late_success_does_not_become_success():
    entered, finish = threading.Event(), threading.Event()
    def handler(req, cancel):
        entered.set()
        assert finish.wait(3)
        assert cancel.is_set()
        return result(req)
    runner = SkillRunner({'navigate_to': handler})
    runner.start(request())
    assert entered.wait(3)
    assert runner.cancel('i')['state'] == 'cancelling'
    assert runner.poll('i')['result'] is None
    with pytest.raises(SkillBusy): runner.start(request('next'))
    with pytest.raises(ValueError): runner.cancel('wrong')
    finish.set()
    runner.worker.join(3)
    assert runner.poll('i')['result']['outcome'] == 'interrupted'
    assert runner.poll('i')['result']['stopped_verified'] is None


def test_deadline_and_wrong_result_identity_fail_closed():
    finish = threading.Event()
    def handler(req, cancel):
        assert finish.wait(3)
        return result(dict(req, invocation_id='other'))
    runner = SkillRunner({'navigate_to': handler})
    runner.start(request(deadline=time.monotonic()+.05))
    assert runner.cancel_event.wait(2)
    assert runner.poll('i')['state'] == 'cancelling'
    finish.set()
    runner.worker.join(3)
    assert runner.poll('i')['result']['outcome'] == 'interrupted'


def test_search_adapters_preserve_original_callbacks():
    calls = []
    def go(pose, **kwargs):
        calls.append((pose, kwargs))
        return 'same-result'
    skills = SearchSkills(go, lambda: 'same-observation')
    assert skills.navigate_to([1, 2, 0], watch_candidates=True) == 'same-result'
    assert skills.return_to_departure([0, 0, 0]) == 'same-result'
    assert skills.observe_target() == 'same-observation'
    assert calls == [([1, 2, 0], {'watch_candidates': True}), ([0, 0, 0], {})]


def test_completed_invocation_id_cannot_be_reused():
    runner=SkillRunner({'navigate_to':lambda req, _:result(req)})
    runner.start(request())
    runner.worker.join(3)
    with pytest.raises(ValueError,match='不得重复'):
        runner.start(request())


def test_late_timer_cannot_cancel_a_new_invocation():
    gate=threading.Event()
    def handler(req,cancel):
        if req['invocation_id']=='second':assert gate.wait(2)
        return result(req)
    runner=SkillRunner({'navigate_to':handler})
    runner.start(request());old_cancel=runner.cancel_event;runner.worker.join(2)
    runner.start(request('second'))
    runner._expire('second',old_cancel)
    assert runner.poll('second')['state']=='running'
    gate.set();runner.worker.join(2)
    assert runner.poll('second')['result']['outcome']=='succeeded'


@pytest.mark.parametrize('mode',['delegate','legacy'])
def test_adapter_modes_preserve_calls_and_return_values(mode):
    calls=[]
    def go(pose,**kwargs):calls.append((pose,kwargs));return 42
    def observe():calls.append(('observe',{}));return True
    skills=make_search_skills(go,observe,mode)
    assert skills.navigate_to([1,2,3],watch_candidates=True)==42
    assert skills.observe_target() is True
    assert skills.return_to_departure([0,0,0])==42
    assert calls==[([1,2,3],{'watch_candidates':True}),('observe',{}),([0,0,0],{})]


@pytest.mark.parametrize('mode',['delegate','legacy'])
def test_return_verifies_same_departure_after_navigation(mode):
    calls=[]
    departure=[.1,.2,.3]
    def navigate(target):calls.append(('navigate',target));return 'navigation-result'
    def verify(target):calls.append(('verify',target))
    skills=make_search_skills(navigate,lambda:None,mode,verify_return=verify)
    assert skills.return_to_departure(departure)=='navigation-result'
    assert calls==[('navigate',departure),('verify',departure)]
    assert calls[0][1] is departure and calls[1][1] is departure


@pytest.mark.parametrize('mode',['delegate','legacy'])
def test_return_does_not_hide_navigate_or_verifier_failure(mode):
    calls=[]
    def failed_navigation(_):calls.append('navigate');raise RuntimeError('navigation failed')
    def verify(_):calls.append('verify')
    skills=make_search_skills(failed_navigation,lambda:None,mode,verify_return=verify)
    with pytest.raises(RuntimeError,match='navigation failed'):skills.return_to_departure([0,0,0])
    assert calls==['navigate']
    def navigation(_):calls.append('navigate again')
    def failed_verification(_):calls.append('verify failed');raise RuntimeError('pose unavailable')
    skills=make_search_skills(navigation,lambda:None,mode,verify_return=failed_verification)
    with pytest.raises(RuntimeError,match='pose unavailable'):skills.return_to_departure([0,0,0])
    assert calls==['navigate','navigate again','verify failed']


def test_invalid_adapter_mode_fails_before_motion():
    with pytest.raises(ValueError):make_search_skills(lambda *_:pytest.fail('motion'),lambda:None,'unknown')


@pytest.mark.parametrize('mode',['delegate','legacy'])
def test_adapter_stop_uses_only_injected_fresh_wheel_verifier(mode):
    calls=[]
    def stop():
        calls.append('wheel_feedback_checked')
        return 'original_result'
    skills=make_search_skills(lambda *_:pytest.fail('unexpected motion'),lambda:None,mode,
                              stop_and_verify=stop)
    assert skills.stop_and_verify() == 'original_result'
    assert calls == ['wheel_feedback_checked']


@pytest.mark.parametrize('mode',['delegate','legacy'])
def test_adapter_stop_fails_closed_and_preserves_verifier_error(mode):
    skills=make_search_skills(lambda *_:None,lambda:None,mode)
    with pytest.raises(RuntimeError,match='unavailable'):skills.stop_and_verify()
    def failed():raise RuntimeError('four-wheel feedback stale')
    skills=make_search_skills(lambda *_:None,lambda:None,mode,stop_and_verify=failed)
    with pytest.raises(RuntimeError,match='four-wheel feedback stale'):skills.stop_and_verify()


def test_unbounded_skill_deadline_rejected():
    runner=SkillRunner({'navigate_to':lambda *_:pytest.fail('should not run')})
    with pytest.raises(ValueError,match='超过'):
        runner.start(request(deadline=time.monotonic()+1e9))
