import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'src/rosdemo_skill_bridge'))
from rosdemo_skill_bridge.core import run_task


REQUEST = {'task':'find_bottle', 'allow_motion':True, 'request_id':'request-123'}


class FakeBackend:
    def __init__(self):
        self.submissions = 0
        self.cancelled = []
        self.current = {'id':'task-1', 'state':'finished', 'outcome':{'code':'success'},
                        'result':{'stopped_verified':True}, 'cancel_requested':False}
    def submit(self, request): self.submissions += 1; self.owner_nonce=request['owner_nonce']; return {'id':'task-1', 'duplicate':False}
    def capabilities(self): return {'schema_version':1,'scoped_preparation_cancel':True,'start_deadline_monotonic':True,'local_task_owner':True,'ownership_bound_submission_v1':True}
    def request_status(self, request_id, owner_nonce=None):
        return {'accepted':bool(self.submissions),'task_id':'task-1' if self.submissions else None,
                'owned_by_caller':bool(owner_nonce and owner_nonce==getattr(self,'owner_nonce',None))}
    def status(self): return {'current':self.current,'motion_ownership':{'state':'free','record':None}}
    def cancel_preparing(self, request_id, owner_nonce): self.cancelled.append(('preparation',request_id))
    def cancel_task(self, task_id, owner_nonce): self.cancelled.append(('task',task_id))


def test_success_is_bound_to_task_and_stop_evidence():
    b = FakeBackend()
    result = run_task(b, REQUEST, threading.Event(), poll_interval=.001)
    assert result['bridge_state'] == 'succeeded' and result['stopped_verified'] is True
    assert b.submissions == 1
    b.current['result']['stopped_verified'] = False
    b.submissions = 0  # Independent scenario, not reuse of the admitted ID.
    result = run_task(b, REQUEST, threading.Event(), poll_interval=.001)
    assert result['bridge_state'] == 'failed' and result['stopped_verified'] is False


def test_terminal_task_requires_clear_handoff_not_just_zero_wheels():
    b=FakeBackend()
    b.status=lambda:{'current':b.current,'motion_ownership':{'state':'reserved','record':{'task_id':'task-1'}}}
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['bridge_state']=='failed' and result['stopped_verified'] is True and result['handoff_clear'] is False
    b.status=lambda:{'current':b.current}
    b.submissions=0
    assert run_task(b,REQUEST,threading.Event(),poll_interval=.001)['bridge_state']=='failed'
    b.status=lambda:{'current':b.current,'motion_ownership':{'state':'free','record':None}}
    b.current['result']['cleanup_errors']=[{'step':'cancel_navigation'}]
    b.submissions=0
    assert run_task(b,REQUEST,threading.Event(),poll_interval=.001)['bridge_state']=='failed'
    b.current['cancel_requested']=True
    b.status=lambda:{'current':b.current,'motion_ownership':{'state':'reserved','record':{'task_id':'task-1'}}}
    b.submissions=0
    cancel=threading.Event();original=b.submit
    def submit(request):cancel.set();return original(request)
    b.submit=submit
    cancelled=run_task(b,REQUEST,cancel,poll_interval=.001)
    assert cancelled['bridge_state']=='interrupted' and cancelled['stopped_verified'] is True


def test_cancel_never_confirms_stop_from_cancel_request_alone():
    b = FakeBackend()
    b.current.update(cancel_requested=True, result={'stopped_verified':False})
    cancel = threading.Event()
    original=b.submit
    def submit(request): cancel.set();return original(request)
    b.submit=submit
    result = run_task(b, REQUEST, cancel, poll_interval=.001)
    assert result['bridge_state'] == 'interrupted'
    assert ('task','task-1') in b.cancelled
    b.current['result']['stopped_verified'] = True
    b.submissions = 0
    cancel.clear()
    result = run_task(b, REQUEST, cancel, poll_interval=.001)
    assert result['bridge_state'] == 'cancelled'


def test_timed_out_submit_is_not_repeated_and_is_reconciled():
    class Uncertain(FakeBackend):
        def submit(self, request):
            self.submissions += 1
            raise TimeoutError('unknown whether manager accepted')
    b = Uncertain()
    result = run_task(b, REQUEST, threading.Event(), poll_interval=.001)
    assert result['bridge_state'] == 'interrupted' and b.submissions == 1
    assert result['reason']=='submission_identity_unconfirmed' and not any(kind=='task' for kind, _ in b.cancelled)


def test_unavailable_manager_cannot_claim_stopped_or_repeat_submission():
    class Offline(FakeBackend):
        def submit(self, request): self.submissions += 1; raise OSError('offline')
        def request_status(self, request_id, owner_nonce=None): raise OSError('offline')
    b = Offline()
    result = run_task(b, REQUEST, threading.Event(), max_seconds=.02,
                      cancel_grace_s=.03, poll_interval=.002)
    assert result['bridge_state'] == 'interrupted'
    assert result['stopped_verified'] is None and b.submissions == 0


def test_only_matching_request_preparation_is_cancelled():
    release = threading.Event()
    class Waiting(FakeBackend):
        def submit(self, request):
            self.submissions += 1
            assert release.wait(1)
            raise RuntimeError('preparation canceled')
        def cancel_preparing(self, request_id, owner_nonce):
            self.cancelled.append(('preparation',request_id)); release.set()
        def request_status(self, request_id, owner_nonce=None): return {'accepted':False}
    b = Waiting(); cancel = threading.Event()
    original=b.submit
    def submit(request):cancel.set();return original(request)
    b.submit=submit
    result = run_task(b, REQUEST, cancel, max_seconds=.03, cancel_grace_s=.06, poll_interval=.001)
    assert ('preparation','request-123') in b.cancelled
    assert result['bridge_state'] == 'interrupted' and result['stopped_verified'] is None


def test_negative_receipt_after_timeout_does_not_assume_the_server_stopped():
    import time
    class Delayed(FakeBackend):
        def submit(self, request):
            self.submissions += 1
            self.when = time.monotonic()
            raise TimeoutError('server still processing')
        def request_status(self, request_id, owner_nonce=None):
            accepted = self.submissions and time.monotonic() - self.when >= .03
            return {'accepted':bool(accepted), 'task_id':'task-1' if accepted else None}
    b=Delayed()
    result=run_task(b,REQUEST,threading.Event(),max_seconds=.2,cancel_grace_s=.2,poll_interval=.002)
    assert result['reason']=='submission_identity_unconfirmed'
    assert ('preparation','request-123') in b.cancelled
    assert not any(kind=='task' for kind, _ in b.cancelled)
    assert b.submissions==1 and result['stopped_verified'] is None


def test_existing_or_duplicate_request_is_not_adopted_or_cancelled():
    b=FakeBackend()
    b.request_status=lambda *_: {'accepted':True,'task_id':'other-task'}
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['reason']=='request_already_exists_or_unknown' and b.submissions==0
    assert b.cancelled==[] and result['stopped_verified'] is None
    class Duplicate(FakeBackend):
        def submit(self, request): self.submissions+=1;return {'id':'other-task','duplicate':True}
    b=Duplicate()
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['reason']=='submission_identity_unconfirmed' and b.cancelled==[]


def test_old_manager_is_rejected_without_any_submission():
    b=FakeBackend();b.capabilities=lambda: {'schema_version':1}
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['reason']=='manager_capabilities_unavailable' and b.submissions==0


def test_current_manager_without_atomic_ownership_capability_never_submits():
    b=FakeBackend()
    b.capabilities=lambda: {'schema_version':1,'scoped_preparation_cancel':True,
                            'start_deadline_monotonic':True,'local_task_owner':True}
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['reason']=='manager_capabilities_unavailable' and b.submissions==0


def test_timed_out_owned_submission_cancels_only_matching_task():
    class Owned(FakeBackend):
        def submit(self, request):
            self.submissions+=1;self.owner_nonce=request['owner_nonce']
            raise TimeoutError('response lost after admission')
        def cancel_task(self, task_id, owner_nonce):
            assert owner_nonce==self.owner_nonce
            super().cancel_task(task_id,owner_nonce)
            self.current['cancel_requested']=True
    b=Owned()
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['bridge_state']=='cancelled' and result['stopped_verified'] is True
    assert b.submissions==1 and ('task','task-1') in b.cancelled


def test_preparation_cancel_error_does_not_hide_owned_admitted_task():
    class Owned(FakeBackend):
        def submit(self, request):
            self.submissions+=1;self.owner_nonce=request['owner_nonce']
            raise TimeoutError('response lost')
        def cancel_preparing(self, request_id, owner_nonce):
            raise RuntimeError('preparation already finished')
        def cancel_task(self, task_id, owner_nonce):
            assert owner_nonce==self.owner_nonce
            super().cancel_task(task_id,owner_nonce)
            self.current['cancel_requested']=True
    b=Owned()
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['bridge_state']=='cancelled' and ('task','task-1') in b.cancelled


def test_uncertain_submit_does_not_take_over_competing_request():
    class Competing(FakeBackend):
        def submit(self, request):
            self.submissions+=1
            raise TimeoutError('another caller won same request id')
        def cancel_preparing(self, request_id, owner_nonce):
            assert owner_nonce and owner_nonce != 'other-owner'
        def request_status(self, request_id, owner_nonce=None):
            return {'accepted':bool(self.submissions),'task_id':'other-task' if self.submissions else None,
                    'owned_by_caller':False}
    b=Competing()
    result=run_task(b,REQUEST,threading.Event(),poll_interval=.001)
    assert result['reason']=='submission_identity_unconfirmed'
    assert b.cancelled==[] and result['stopped_verified'] is None


def test_cancel_already_requested_does_not_submit():
    b=FakeBackend();cancel=threading.Event();cancel.set()
    result=run_task(b,REQUEST,cancel,poll_interval=.001)
    assert result['reason']=='cancelled_before_submission' and b.submissions==0
