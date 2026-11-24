from dataclasses import dataclass
from pathlib import Path
import sys
import threading
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from skills.synchronous_contracts import SynchronousSearchContracts
from skills.visual_evidence import VisualEvidenceResult


class Existing:
    def __init__(self):self.effects=[]
    def navigate_to(self,pose,**kw):self.effects.append(('navigate',pose,kw,threading.get_ident()));return True
    def observe_target(self):return None
    def return_to_departure(self,pose):self.effects.append(('return',pose));return True
    def stop_and_verify(self):return None
    def save_visual_evidence(self,e):return VisualEvidenceResult(None,'missing original')


def journal(existing,**kw):
    args=dict(task_id='task',target='bottle',context_ref='context',policy_digest='policy',
              check_context=lambda:None,record=lambda *a:None)
    args.update(kw);return SynchronousSearchContracts(existing,**args)


def test_existing_callback_stays_on_same_thread_without_changing_outcome_or_stop_facts():
    existing=Existing();port=journal(existing)
    assert port.navigate_to([1,2,0],watch_candidates=True) is True
    assert existing.effects[0]==('navigate',[1,2,0],{'watch_candidates':True},threading.get_ident())
    assert port.observe_target() is None
    assert port.return_to_departure([0,0,0]) is True
    assert port.stop_and_verify() is None
    rows=port.summary()['calls']
    assert len({r['request']['invocation_id'] for r in rows})==4
    assert rows[1]['result']['outcome']=='NOT_FOUND'
    assert rows[-1]['result']['stopped_verified'] is None
    assert all(row['result']['cleanup_verified'] is None for row in rows)
    assert not port.summary()['independent_authority']


def test_original_interrupt_propagates_and_no_second_operation_is_created():
    existing=Existing();events=[]
    def stop():raise KeyboardInterrupt('operator')
    existing.stop_and_verify=stop
    port=journal(existing,record=lambda kind,data:events.append(kind))
    with pytest.raises(KeyboardInterrupt):port.stop_and_verify()
    assert events==['skill_invocation_started','skill_invocation_interrupted']
    assert port.summary()['calls'][0]['result']['outcome']=='UNKNOWN'


def test_context_failure_before_call_does_not_execute_and_after_call_is_unknown():
    existing=Existing();calls=[]
    def fail():calls.append('check');raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')
    port=journal(existing,check_context=fail)
    with pytest.raises(AuthorityError):port.navigate_to([1,0,0])
    assert not existing.effects
    def second():
        calls.append('check')
        if len(calls)>2:raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')
    port=journal(existing,check_context=second)
    with pytest.raises(AuthorityError):port.navigate_to([1,0,0])
    assert port.summary()['calls'][0]['result']['outcome']=='UNKNOWN'


def test_photo_failure_is_separate_and_wrong_task_cannot_reuse_confirmation():
    @dataclass
    class Evidence:
        task_id:str='task'
        target_class:str='bottle'
        first_stamp_ns:int=1
        second_stamp_ns:int=2
    port=journal(Existing())
    value=port.save_visual_evidence(Evidence())
    assert value.photo is None and port.summary()['calls'][0]['result']['reason_code']=='CAPTURE_FAILED'
    with pytest.raises(AuthorityError):port.save_visual_evidence(Evidence(task_id='old'))


def test_cross_thread_call_rejected_without_spinning_existing_ros_node_again():
    existing=Existing();port=journal(existing);errors=[]
    def run():
        try:port.navigate_to([1,0,0])
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=run);thread.start();thread.join(1)
    assert errors and errors[0].code=='SYNCHRONOUS_SKILL_THREAD_MISMATCH' and not existing.effects
