"""Ownership is scoped to cooperating clients; no ROS or real motion."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from task_manager import Conflict, Manager as RealManager, PreparationPending
from fake_admission_gate import FakeAdmissionGate

class Manager(RealManager):
    def __init__(self, *args, **kwargs):
        if kwargs.get("spawn", subprocess.Popen) is not subprocess.Popen:
            kwargs.setdefault("gate_factory", FakeAdmissionGate)
        super().__init__(*args, **kwargs)

NONCE_A = 'A' * 43
NONCE_B = 'B' * 43
REQUEST = {'task':'find_bottle', 'allow_motion':True, 'request_id':'shared-request-id'}

def bound(nonce, seconds=30):
    return dict(REQUEST, owner_nonce=nonce, start_deadline_monotonic_s=time.monotonic()+seconds)


class FakeProcess:
    pid = 932821
    def __init__(self): self.signals = []
    def poll(self): return None
    def send_signal(self, signum): self.signals.append(signum)


def test_atomic_owner_binding_pending_cancel_and_no_secret_leaks(tmp_path):
    entered, unblock = threading.Event(), threading.Event()
    process, errors, responses = FakeProcess(), [], []
    def probe(_):
        entered.set()
        assert unblock.wait(3)
        return {'ready':True}
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a,**kw:process, preflight=probe)
    def submit():
        try: responses.append(manager.start(bound(NONCE_A)))
        except Exception as exc: errors.append(exc)
    thread = threading.Thread(target=submit)
    thread.start()
    assert entered.wait(3)
    try:
        with pytest.raises(PreparationPending):
            manager.owned_request_status(REQUEST['request_id'], NONCE_A)
        assert manager.cancel_preparation(REQUEST['request_id'], NONCE_B) is False
        with pytest.raises(Conflict):
            manager.start(bound(NONCE_B))
        assert not manager.preparation_cancel.is_set()
    finally:
        unblock.set()
        thread.join(3)
    assert not thread.is_alive() and not errors and len(responses)==1
    task_id=responses[0]['id']
    assert manager.owned_request_status(REQUEST['request_id'], NONCE_A)['task_id']==task_id
    foreign=manager.owned_request_status(REQUEST['request_id'], NONCE_B)
    assert foreign['owned_by_caller'] is False and foreign['task_id'] is None and foreign['accepted'] is None
    with pytest.raises(Conflict):manager.cancel(task_id, NONCE_B)
    with pytest.raises(Conflict):manager.start(bound(NONCE_B))
    with pytest.raises(Conflict):manager.start(REQUEST)  # plain request cannot adopt an Action task
    assert not process.signals
    manager.cancel(task_id, NONCE_A)
    assert process.signals == [signal.SIGINT]
    assert NONCE_A not in json.dumps(manager.status())
    assert NONCE_A not in (tmp_path/'state'/'manager.json').read_text()
    assert NONCE_A not in (tmp_path/'state'/'events.jsonl').read_text()
    manager.log.close()
    manager.motion_ownership.close_without_release()


def test_nonce_binding_survives_restart_and_never_adopts_legacy(tmp_path):
    root, photos = tmp_path/'state', tmp_path/'photos'
    first = Manager(root, photos, tmp_path/'launcher', spawn=lambda *a,**kw:FakeProcess())
    response = first.start(bound(NONCE_A))
    first.log.close()
    first.motion_ownership.close_without_release()
    restored = Manager(root, photos, tmp_path/'launcher',
                       spawn=lambda *a,**kw:pytest.fail('restart must not launch'))
    receipt=restored.owned_request_status(REQUEST['request_id'], NONCE_A)
    assert receipt['owned_by_caller'] is True and receipt['task_id']==response['id']
    assert restored.current['state']=='interrupted'
    assert restored.owned_request_status(REQUEST['request_id'], NONCE_B)['task_id'] is None
    assert restored.start(bound(NONCE_A))['duplicate'] is True
    with pytest.raises(Conflict):restored.start(bound(NONCE_B))

    legacy = Manager(tmp_path/'legacy', tmp_path/'other-photos', tmp_path/'launcher',
                     spawn=lambda *a,**kw:FakeProcess())
    item=legacy.start(REQUEST)
    assert legacy.owned_request_status(REQUEST['request_id'],NONCE_A)['accepted'] is None
    with pytest.raises(Conflict):legacy.start(bound(NONCE_A))
    with pytest.raises(Conflict):legacy.cancel(item['id'],NONCE_A)
    legacy.cancel(item['id'])  # operator stop remains available without an owner capability
    assert legacy.process.signals == [signal.SIGINT]
    legacy.log.close()
    legacy.motion_ownership.close_without_release()


def test_corrupted_receipt_store_never_confirms_rejection(tmp_path):
    root=tmp_path/'state';root.mkdir()
    (root/'manager.json').write_text('{unfinished')
    manager=Manager(root,tmp_path/'photos',tmp_path/'launcher')
    assert manager.recovery_error is not None
    with pytest.raises(PreparationPending):manager.request_status(REQUEST['request_id'])
    with pytest.raises(PreparationPending):manager.owned_request_status(REQUEST['request_id'],NONCE_A)


def test_owner_cancellation_during_probe_prevents_launch(tmp_path):
    entered, unblock, errors, spawns = threading.Event(), threading.Event(), [], []
    def probe(_):
        entered.set()
        assert unblock.wait(3)
        return {'ready':True}
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:spawns.append(1),preflight=probe)
    def submit():
        try:manager.start(bound(NONCE_A))
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    assert entered.wait(3)
    try:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
    finally:
        unblock.set();worker.join(3)
    assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
    assert spawns==[] and manager.motion_ownership.inspect()['state']=='free'


def test_spawn_cancel_boundary_is_linearized_and_operator_stop_works(tmp_path):
    entered, unblock, cancelled = threading.Event(), threading.Event(), []
    process, results, errors = FakeProcess(), [], []
    def spawn(*args, **kwargs):
        entered.set()
        assert unblock.wait(3)
        return process
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=spawn)
    def submit():
        try:results.append(manager.start(bound(NONCE_A)))
        except Exception as exc:errors.append(exc)
    starter=threading.Thread(target=submit)
    starter.start()
    assert entered.wait(3)
    waiter=threading.Thread(target=lambda:cancelled.append(manager.cancel_preparation(REQUEST['request_id'],NONCE_A)))
    waiter.start()
    try:
        waiter.join(1)
        assert not waiter.is_alive() and cancelled==[True], 'cancel blocked behind spawn'
    finally:
        unblock.set()
    starter.join(3);waiter.join(3)
    assert not starter.is_alive() and not waiter.is_alive()
    assert cancelled==[True]  # cancellation remains responsive while spawn blocks
    task_id=manager.owned_request_status(REQUEST['request_id'],NONCE_A)['task_id']
    assert task_id==manager.current['id'] and results==[]
    assert len(errors)==1 and isinstance(errors[0],Conflict)
    assert manager.current['state']=='cancelling'
    assert manager.current['cancel_requested'] is True
    manager.cancel(task_id)  # human/operator stop remains available and is idempotent
    assert process.signals==[signal.SIGINT]
    manager.log.close()
    manager.motion_ownership.close_without_release()


def test_bound_cancel_survives_preparation_handoff_before_manager_unlock(tmp_path):
    """The scoped cancel path stays responsive while the manager lock is held."""
    handoff, resume = threading.Event(), threading.Event()
    process = FakeProcess()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    underlying=manager.lock
    class PausedUnlock:
        def __enter__(self):underlying.acquire();return self
        def __exit__(self,*args):
            if (manager.active_bound_submission is not None and manager.preparation_cancel is None
                    and threading.current_thread() is starter and not handoff.is_set()):
                handoff.set()
                assert resume.wait(3)
            underlying.release()
    manager.lock=PausedUnlock()
    results=[]
    starter=threading.Thread(target=lambda:results.append(manager.start(bound(NONCE_A))))
    starter.start()
    assert handoff.wait(3)
    try:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_B) is False
        assert manager.cancel_preparation('another-request',NONCE_A) is False
        assert manager.cancel_preparation() is False  # operator preparation-only cancellation
        assert process.signals==[]
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
        assert process.signals==[signal.SIGINT]
    finally:
        resume.set();starter.join(3)
    assert not starter.is_alive() and len(results)==1
    assert manager.status()['current']['state']=='cancelling'
    assert manager.current['cancel_requested'] is True
    assert manager.current.get('result') is None  # a signal is not stop evidence
    assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
    assert process.signals==[signal.SIGINT]
    manager.log.close();manager.motion_ownership.close_without_release()


def test_bound_cancel_stays_available_after_start_returns_and_clears_on_exit(tmp_path):
    class FinishedProcess(FakeProcess):
        code=None
        def poll(self):return self.code
    process=FinishedProcess()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    manager.start(bound(NONCE_A))
    assert manager.cancel_preparation(REQUEST['request_id'],NONCE_B) is False
    assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
    assert process.signals==[signal.SIGINT]
    process.code=1
    manager.poll()
    assert manager.active_bound_submission is None
    assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is False
    assert manager.current['result']['stopped_verified'] is False
    manager.motion_ownership.close_without_release()


def test_duplicate_preparation_cannot_mask_active_owner_cancel(tmp_path):
    entered, resume = threading.Event(), threading.Event()
    process=FakeProcess()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    manager.start(bound(NONCE_A))
    original=manager._start
    def slow_duplicate(*args):
        entered.set()
        assert resume.wait(3)
        return original(*args)
    manager._start=slow_duplicate
    errors=[]
    def duplicate():
        try:manager.start(bound(NONCE_B))
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=duplicate);worker.start();assert entered.wait(3)
    try:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_B) is True
        assert process.signals==[]  # a different owner only cancels its preparation
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
        assert process.signals==[signal.SIGINT]
    finally:
        resume.set();worker.join(3)
    assert not worker.is_alive() and errors and isinstance(errors[0],Conflict)
    assert manager.status()['current']['state']=='cancelling'
    manager.log.close();manager.motion_ownership.close_without_release()


def test_bound_request_requires_short_monotonic_start_deadline(tmp_path):
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:pytest.fail('invalid request spawned'))
    with pytest.raises(ValueError):manager.start(dict(REQUEST,owner_nonce=NONCE_A))
    with pytest.raises(ValueError):manager.start(bound(NONCE_A,seconds=61))
    with pytest.raises(Conflict):manager.start(bound(NONCE_A,seconds=-1))
    assert manager.motion_ownership.inspect()['state']=='free'


def test_cancellation_during_launch_record_write_prevents_spawn(tmp_path):
    entered, unblock, errors, spawned = threading.Event(), threading.Event(), [], []
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:spawned.append(1))
    update=manager.motion_ownership.update
    def slow_update(phase, *args):
        update(phase,*args)
        if phase=='launching':
            entered.set()
            assert unblock.wait(3)
    manager.motion_ownership.update=slow_update
    def submit():
        try:manager.start(bound(NONCE_A))
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    assert entered.wait(3)
    try:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_B) is False
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
    finally:
        unblock.set();worker.join(3)
    assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
    assert spawned==[]
    assert manager.motion_ownership.inspect()['record']['phase']=='launching'
    assert manager.current['state']=='interrupted'
    manager.motion_ownership.close_without_release()


def test_deadline_during_launch_record_write_prevents_spawn(tmp_path):
    spawned=[]
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:spawned.append(1))
    update=manager.motion_ownership.update
    def slow_update(phase,*args):
        update(phase,*args)
        if phase=='launching':time.sleep(.6)
    manager.motion_ownership.update=slow_update
    with pytest.raises(Conflict,match='期限'):
        manager.start(bound(NONCE_A,seconds=.4))
    assert spawned==[] and manager.current['state']=='interrupted'
    assert manager.motion_ownership.inspect()['record']['phase']=='launching'
    manager.motion_ownership.close_without_release()


def test_deadline_elapsed_during_spawn_requests_stop_and_retains_owner(tmp_path):
    process=FakeProcess()
    def slow_spawn(*args,**kwargs):
        time.sleep(.6)
        return process
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=slow_spawn)
    with pytest.raises(Conflict,match='许可未确认'):manager.start(bound(NONCE_A,seconds=.4))
    assert process.signals==[signal.SIGINT]
    assert manager.current['state']=='cancelling' and manager.current['cancel_requested'] is True
    assert manager.motion_ownership.inspect()['record']['phase']=='active'
    assert not (manager.current.get('result') or {}).get('stopped_verified')
    manager.log.close();manager.motion_ownership.close_without_release()


def test_cancel_delivered_while_post_spawn_owner_persistence_is_stalled(tmp_path):
    entered, unblock, errors = threading.Event(), threading.Event(), []
    process=FakeProcess()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    update=manager.motion_ownership.update
    def slow_update(phase,*args):
        if phase=='active':
            entered.set()
            assert unblock.wait(3)
        update(phase,*args)
    manager.motion_ownership.update=slow_update
    def submit():
        try:manager.start(bound(NONCE_A))
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    assert entered.wait(3)
    try:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_B) is False
        assert process.signals==[]
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
        assert process.signals==[signal.SIGINT]  # before stalled I/O resumes
    finally:
        unblock.set();worker.join(3)
    assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
    assert manager.current['state']=='cancelling' and manager.current['cancel_requested'] is True
    assert manager.motion_ownership.inspect()['record']['phase']=='active'
    manager.log.close();manager.motion_ownership.close_without_release()


def test_cancel_delivered_while_started_event_is_stalled(tmp_path):
    entered, unblock, errors = threading.Event(), threading.Event(), []
    process=FakeProcess()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    event=manager._event
    def slow_event(code,message):
        if code=='task_started':
            entered.set()
            assert unblock.wait(3)
        event(code,message)
    manager._event=slow_event
    def submit():
        try:manager.start(bound(NONCE_A))
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    assert entered.wait(3)
    try:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
        assert process.signals==[signal.SIGINT]
    finally:
        unblock.set();worker.join(3)
    assert not worker.is_alive() and not errors
    assert manager.current['state']=='cancelling' and manager.current['cancel_requested'] is True
    assert manager.motion_ownership.inspect()['record']['phase']=='active'
    manager.log.close();manager.motion_ownership.close_without_release()


@pytest.mark.parametrize('slow_point', ['active_owner', 'started_event'])
def test_start_deadline_elapsed_in_post_spawn_persistence_requests_stop(tmp_path, slow_point):
    process = FakeProcess()
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **kw: process)
    update = manager.motion_ownership.update
    original_event = manager._event
    def slow_update(phase, *args):
        if phase == 'active' and slow_point == 'active_owner':time.sleep(.6)
        return update(phase, *args)
    def slow_event(code, message):
        if code == 'task_started' and slow_point == 'started_event':time.sleep(.6)
        return original_event(code, message)
    manager.motion_ownership.update = slow_update
    manager._event = slow_event
    if slow_point == 'active_owner':
        with pytest.raises(Conflict,match='许可未确认'):manager.start(bound(NONCE_A,seconds=.4))
    else:
        assert manager.start(bound(NONCE_A,seconds=.4))['duplicate'] is False
    assert process.signals == [signal.SIGINT]
    assert manager.current['state'] == 'cancelling'
    assert manager.current['cancel_requested'] is True
    assert not (manager.current.get('result') or {}).get('stopped_verified')
    assert manager.motion_ownership.inspect()['state'] == 'reserved'
    manager.log.close();manager.motion_ownership.close_without_release()


@pytest.mark.parametrize('failure_point', ['active_owner', 'started_event', 'all_events'])
def test_post_spawn_persistence_failure_requests_stop_and_keeps_owner(tmp_path, failure_point):
    process = FakeProcess()
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **kw: process)
    update = manager.motion_ownership.update
    original_event = manager._event
    def broken_update(phase, *args):
        if phase == 'active' and failure_point == 'active_owner':
            raise OSError('simulated owner persistence failure')
        return update(phase, *args)
    def broken_event(code, message):
        if failure_point == 'all_events' or (code == 'task_started' and failure_point == 'started_event'):
            raise OSError('simulated event storage failure')
        return original_event(code, message)
    manager.motion_ownership.update = broken_update
    manager._event = broken_event
    with pytest.raises(OSError):
        manager.start(bound(NONCE_A))
    assert process.signals == [signal.SIGINT]
    assert manager.process is process
    assert manager.current['state'] == 'cancelling'
    assert manager.current['cancel_requested'] is True
    assert not (manager.current.get('result') or {}).get('stopped_verified')
    assert manager.motion_ownership.inspect()['state'] == 'reserved'
    assert manager.requests[REQUEST['request_id']] == manager.current['id']
    manager.log.close();manager.motion_ownership.close_without_release()


def test_post_spawn_persistence_failure_does_not_claim_stop_if_signal_fails(tmp_path):
    class FailedSignal(FakeProcess):
        def send_signal(self, signum):raise OSError('signal unavailable')
    process = FailedSignal()
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **kw: process)
    original_event = manager._event
    def broken_event(code, message):
        if code == 'task_started':raise OSError('storage failed')
        return original_event(code, message)
    manager._event = broken_event
    with pytest.raises(OSError, match='storage failed'):
        manager.start(bound(NONCE_A))
    assert manager.current['state'] == 'cancelling'
    assert manager.current['cancel_requested'] is False
    assert not (manager.current.get('result') or {}).get('stopped_verified')
    assert manager.motion_ownership.inspect()['state'] == 'reserved'
    assert any(row['code'] == 'cancel_delivery_failed' for row in manager.event_list(0))
    manager.log.close();manager.motion_ownership.close_without_release()


def test_failed_cancel_signal_is_reported_and_owner_is_retained(tmp_path):
    entered, unblock = threading.Event(), threading.Event()
    class FailedSignal(FakeProcess):
        def send_signal(self, signum):raise OSError('simulated signal failure')
    process=FailedSignal()
    def spawn(*args,**kwargs):
        entered.set()
        assert unblock.wait(3)
        return process
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=spawn)
    errors=[]
    def submit():
        try:manager.start(bound(NONCE_A))
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit)
    worker.start();assert entered.wait(3)
    try:assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
    finally:unblock.set();worker.join(3)
    assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
    assert manager.current['state']=='cancelling' and manager.current['cancel_requested'] is False
    assert manager.motion_ownership.inspect()['state']=='reserved'
    assert any(row['code']=='cancel_delivery_failed' for row in manager.event_list(0))
    manager.log.close();manager.motion_ownership.close_without_release()


@pytest.mark.parametrize('scoped', [False, True])
def test_fresh_executor_progress_cannot_hide_failed_cancel(tmp_path, scoped):
    class RetryableSignal(FakeProcess):
        fail=True
        def send_signal(self, signum):
            if self.fail:raise OSError('simulated unavailable signal')
            super().send_signal(signum)
    process=RetryableSignal()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    result=manager.start(bound(NONCE_A) if scoped else REQUEST)
    if scoped:
        assert manager.cancel_preparation(REQUEST['request_id'],NONCE_A) is True
        manager.poll()  # report scoped cancellation under manager lock
    else:
        with pytest.raises(Conflict,match='未送达'):manager.cancel(result['id'])
    assert manager.current['state']=='cancelling'
    assert manager.current['cancel_requested'] is False  # retry remains possible
    directory=Path(manager.current['directory']);directory.mkdir()
    (directory/'status.json').write_text(json.dumps({'state':'observing','message':'正常观察',
        'task_id':result['id'],'updated_unix_s':time.time()}))
    for _ in range(2):
        manager.poll()
        assert manager.current['state']=='cancelling'
        assert '未送达' in manager.current['message']
        assert not (manager.current.get('result') or {}).get('stopped_verified')
    process.fail=False
    manager.cancel(result['id'],NONCE_A if scoped else None)
    assert process.signals==[signal.SIGINT]
    assert manager.current['state']=='cancelling' and manager.current['cancel_requested'] is True
    manager.log.close();manager.motion_ownership.close_without_release()


def test_operator_and_scoped_cancel_share_one_signal_delivery(tmp_path):
    entered, release=threading.Event(),threading.Event()
    class SlowSignal(FakeProcess):
        def send_signal(self, signum):
            self.signals.append(signum)
            entered.set()
            assert release.wait(3)
    process=SlowSignal()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',spawn=lambda *a,**kw:process)
    task_id=manager.start(bound(NONCE_A))['id']
    errors=[];scoped=[]
    def operator_cancel():
        try:manager.cancel(task_id)
        except Exception as exc:errors.append(exc)
    first=threading.Thread(target=operator_cancel)
    second=threading.Thread(target=lambda:scoped.append(manager.cancel_preparation(REQUEST['request_id'],NONCE_A)))
    first.start();assert entered.wait(3)
    second.start()
    try:
        time.sleep(.05)
        assert process.signals==[signal.SIGINT]
    finally:
        release.set();first.join(3);second.join(3)
    assert not first.is_alive() and not second.is_alive() and not errors
    assert scoped==[True] and process.signals==[signal.SIGINT]
    assert manager.current['state']=='cancelling' and manager.current['cancel_requested'] is True
    assert not (manager.current.get('result') or {}).get('stopped_verified')
    manager.log.close();manager.motion_ownership.close_without_release()


HTTP_CHILD = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, os.environ['TEST_TASK_DIR'])
import server
OriginalManager=server.Manager
sys.path.insert(0, os.path.join(os.environ['TEST_TASK_DIR'], 'tests'))
from fake_admission_gate import FakeAdmissionGate
class FakeProcess:
 pid=932821
 def __init__(self):self.stopped=False
 def poll(self):return 0 if self.stopped else None
 def send_signal(self,signum):
  Path(os.environ['TEST_SIGNAL']).write_text(str(signum));self.stopped=True
class SafeManager(OriginalManager):
 def __init__(self,*args,**kwargs):
  def spawn(*a,**kw):
   if os.environ.get('TEST_SPAWN_ENTERED'):
    Path(os.environ['TEST_SPAWN_ENTERED']).touch()
    deadline=time.monotonic()+12
    while not Path(os.environ['TEST_SPAWN_RELEASE']).exists() and time.monotonic()<deadline:time.sleep(.01)
   return FakeProcess()
  kwargs['spawn']=spawn
  kwargs['gate_factory']=FakeAdmissionGate
  super().__init__(*args,**kwargs)
server.Manager=SafeManager
# Explicitly test-only shim: production server never exposes a switch.
if os.environ.get('TEST_ONLY_ACCEPT_BOUND')=='1':
 server.submit_task=lambda manager,payload:manager.start(payload)
real_run=server.subprocess.run
def fake_run(command,*args,**kwargs):
 if isinstance(command,list) and 'preflight' in command:
  Path(os.environ['TEST_ENTERED']).write_text('entered')
  deadline=time.monotonic()+12
  while not Path(os.environ['TEST_RELEASE']).exists() and time.monotonic()<deadline:time.sleep(.01)
  class Result:
   returncode=0
   stdout=json.dumps({'ready':True,'issues':[],'motion_submitted':False,'loaded_map':{'prefix':'/test/map','mode':'localization','sha256':'a'*64,'disk_bundle':{'source':'disk_artifact_snapshot','algorithm':'sha256_manifest_artifacts_v1','digest':'2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b','files':{e:{'sha256':'a'*64} for e in ('.yaml','.pgm','.posegraph','.data')}},'publisher_session':{'scope':'observed_dds_publisher_endpoints','expected':{'node':'/slam_toolbox','map_gid':'01'*24,'tf_gid':'02'*24},'invalidated':False,'error':None}}})
  return Result()
 return real_run(command,*args,**kwargs)
server.subprocess.run=fake_run
server.main()
'''


def wait_for_http_server(proc, state, port, timeout=10):
    """Token creation precedes listen(); verify an authenticated read is ready."""
    deadline=time.monotonic()+timeout
    last_error='token or HTTP listener not ready'
    while time.monotonic()<deadline:
        if proc.poll() is not None:
            detail=proc.stderr.read().decode(errors='replace') if proc.stderr else ''
            pytest.fail(f'fixture server exited ({proc.returncode}): {detail}')
        try:
            token=(state/'access_token').read_text().strip()
            if not token:raise ValueError('empty token')
            req=urllib.request.Request(f'http://127.0.0.1:{port}/api/v1/bridge-capabilities',
                                       headers={'Authorization':'Bearer '+token})
            with urllib.request.urlopen(req,timeout=.3) as response:
                if json.load(response).get('schema_version')!=1:raise ValueError('unexpected readiness response')
            return token
        except (OSError, ValueError) as exc:
            last_error=f'{type(exc).__name__}: {exc}'
            time.sleep(.05)
    pytest.fail(f'fixture HTTP server was not ready within {timeout}s; '
                f'child={proc.poll()}, last_error={last_error}')


def test_http_binding_and_nonce_redaction(tmp_path):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env=dict(os.environ,TEST_TASK_DIR=str(Path(__file__).resolve().parents[1]),
             TEST_ENTERED=str(tmp_path/'entered'),TEST_RELEASE=str(tmp_path/'release'),
             TEST_SIGNAL=str(tmp_path/'signal'),TEST_ONLY_ACCEPT_BOUND='1')
    proc=subprocess.Popen([sys.executable,'-c',HTTP_CHILD,'--host','127.0.0.1',
                           '--port',str(port),'--state-dir',str(tmp_path/'state')],
                          env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    url=f'http://127.0.0.1:{port}'
    try:
        token=wait_for_http_server(proc,tmp_path/'state',port)
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
        def request(path,body=None):
            req=urllib.request.Request(url+'/api/v1/'+path,headers=headers,
                  data=None if body is None else json.dumps(body).encode())
            with urllib.request.urlopen(req,timeout=5) as response:return json.load(response)
        # No capability is advertised until the entire bridge protocol is validated.
        assert request('bridge-capabilities').get('ownership_bound_submission_v1') is not True
        responses=[]
        worker=threading.Thread(target=lambda:responses.append(request('tasks',bound(NONCE_A))))
        worker.start()
        for _ in range(100):
            if (tmp_path/'entered').exists():break
            time.sleep(.05)
        assert (tmp_path/'entered').exists()
        with pytest.raises(urllib.error.HTTPError) as pending:
            request('bridge/receipt',{'request_id':REQUEST['request_id'],'owner_nonce':NONCE_A})
        assert pending.value.code==503 and json.load(pending.value)['code']=='REQUEST_STATUS_UNCERTAIN'
        foreign=request('preparation/cancel',{'request_id':REQUEST['request_id'],'owner_nonce':NONCE_B})
        assert foreign['task_preparation_cancel_requested'] is False
        (tmp_path/'release').touch();worker.join(5)
        assert not worker.is_alive() and len(responses)==1
        task_id=responses[0]['id']
        assert request('bridge/receipt',{'request_id':REQUEST['request_id'],'owner_nonce':NONCE_A})['task_id']==task_id
        assert request('bridge/receipt',{'request_id':REQUEST['request_id'],'owner_nonce':NONCE_B})['task_id'] is None
        with pytest.raises(urllib.error.HTTPError) as denied:
            request('cancel',{'task_id':task_id,'owner_nonce':NONCE_B})
        assert denied.value.code==409 and not (tmp_path/'signal').exists()
        # Null must not accidentally invoke the unscoped operator cancellation.
        with pytest.raises(urllib.error.HTTPError) as invalid:
            request('cancel',{'task_id':task_id,'owner_nonce':None})
        assert invalid.value.code==400 and not (tmp_path/'signal').exists()
        assert request('cancel',{'task_id':task_id,'owner_nonce':NONCE_A})['cancel_requested'] is True
        assert (tmp_path/'signal').exists()
        for value in (request('status'),request('service-diagnostics')):
            assert NONCE_A not in json.dumps(value) and NONCE_B not in json.dumps(value)
        for path in (tmp_path/'state'/'manager.json',tmp_path/'state'/'events.jsonl'):
            assert NONCE_A not in path.read_text() and NONCE_B not in path.read_text()
    finally:
        (tmp_path/'release').touch()
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()


def test_action_timeout_while_spawn_hangs_still_cancels_returned_process(tmp_path):
    """Exercise real HTTP manager + bridge core with a fake blocking Popen."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    state=tmp_path/'state'
    env=dict(os.environ,TEST_TASK_DIR=str(Path(__file__).resolve().parents[1]),
             TEST_ENTERED=str(tmp_path/'entered'),TEST_RELEASE=str(tmp_path/'release'),
             TEST_SIGNAL=str(tmp_path/'signal'),TEST_SPAWN_ENTERED=str(tmp_path/'spawn-entered'),
             TEST_SPAWN_RELEASE=str(tmp_path/'spawn-release'),TEST_ONLY_ACCEPT_BOUND='1')
    (tmp_path/'release').touch()
    proc=subprocess.Popen([sys.executable,'-c',HTTP_CHILD,'--host','127.0.0.1',
                           '--port',str(port),'--state-dir',str(state)],env=env,
                          stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'src'/'rosdemo_skill_bridge'))
    from rosdemo_skill_bridge.core import LocalBackend,run_task
    try:
        wait_for_http_server(proc,state,port)
        backend=LocalBackend(token_path=state/'access_token',port=port,timeout=.3)
        # Capability remains disabled in production; inject it only for this
        # fault simulation to exercise the bridge's bounded cancellation.
        backend.capabilities=lambda:{'schema_version':1,'scoped_preparation_cancel':True,
            'start_deadline_monotonic':True,'local_task_owner':True,'ownership_bound_submission_v1':True}
        cancelled, results=threading.Event(),[]
        runner=threading.Thread(target=lambda:results.append(run_task(backend,REQUEST,cancelled,
                                        max_seconds=2,cancel_grace_s=.4,poll_interval=.02)))
        runner.start()
        for _ in range(100):
            if (tmp_path/'spawn-entered').exists():break
            time.sleep(.03)
        assert (tmp_path/'spawn-entered').exists()
        assert backend.cancel_preparing(REQUEST['request_id'],NONCE_B)['task_preparation_cancel_requested'] is False
        cancelled.set()
        runner.join(3)
        assert not runner.is_alive() and results[0]['bridge_state']=='interrupted'
        assert results[0]['stopped_verified'] is None
        assert not (tmp_path/'signal').exists()
        (tmp_path/'spawn-release').touch()
        for _ in range(100):
            if (tmp_path/'signal').exists():break
            time.sleep(.03)
        assert (tmp_path/'signal').read_text()==str(signal.SIGINT)
    finally:
        (tmp_path/'spawn-release').touch()
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()


def test_production_http_rejects_all_nonce_submissions_without_side_effects(tmp_path):
    """Exercise the actual production handler, without the fixture shim."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    state=tmp_path/'state'
    env=dict(os.environ,TEST_TASK_DIR=str(Path(__file__).resolve().parents[1]),
             TEST_ENTERED=str(tmp_path/'entered'),TEST_RELEASE=str(tmp_path/'release'),
             TEST_SIGNAL=str(tmp_path/'signal'),TEST_SPAWN_ENTERED=str(tmp_path/'spawn-entered'),
             TEST_SPAWN_RELEASE=str(tmp_path/'spawn-release'))
    env.pop('TEST_ONLY_ACCEPT_BOUND',None)
    (tmp_path/'release').touch();(tmp_path/'spawn-release').touch()
    proc=subprocess.Popen([sys.executable,'-c',HTTP_CHILD,'--host','127.0.0.1',
                           '--port',str(port),'--state-dir',str(state)],env=env,
                          stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        token=wait_for_http_server(proc,state,port)
        headers={'Authorization':'Bearer '+token,
                 'Content-Type':'application/json'}
        def request(path,body=None):
            req=urllib.request.Request(f'http://127.0.0.1:{port}/api/v1/'+path,headers=headers,
                    data=None if body is None else json.dumps(body).encode())
            with urllib.request.urlopen(req,timeout=4) as response:return json.load(response)
        assert request('bridge-capabilities').get('ownership_bound_submission_v1') is not True
        for nonce in (NONCE_A,None,'bad'):
            with pytest.raises(urllib.error.HTTPError) as denied:
                request('tasks',dict(REQUEST,owner_nonce=nonce,start_deadline_monotonic_s=time.monotonic()+5))
            assert denied.value.code==400
        assert not (tmp_path/'entered').exists() and not (tmp_path/'spawn-entered').exists()
        assert not (state/'manager.json').exists()
        receipt=request('bridge/receipt',{'request_id':REQUEST['request_id'],'owner_nonce':NONCE_A})
        assert receipt['accepted'] is False and receipt['task_id'] is None
        cancelled=request('preparation/cancel',{'request_id':REQUEST['request_id'],'owner_nonce':NONCE_A})
        assert cancelled['task_preparation_cancel_requested'] is False
        started=request('tasks',REQUEST)
        assert started['id'] and (tmp_path/'entered').exists() and (tmp_path/'spawn-entered').exists()
    finally:
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()
