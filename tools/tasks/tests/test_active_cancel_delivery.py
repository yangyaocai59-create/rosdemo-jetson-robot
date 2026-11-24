"""Exact task/process cancellation before blocked state I/O; fake processes."""
import json
from pathlib import Path
import signal
import sys
import threading

import pytest

TOOLS=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(TOOLS/'tasks'))
sys.path.insert(0,str(Path(__file__).parent))
from task_manager import Manager,Conflict
from fake_admission_gate import FakeAdmissionGate

REQUEST={'task':'find_bottle','allow_motion':True,'request_id':'cancel-delivery-1'}


class Process:
    def __init__(self,pid=931234):
        self.pid=pid;self.code=None;self.signals=[];self.attempts=0
        self.delivered=threading.Event();self.fail=False
    def poll(self):return self.code
    def send_signal(self,sig):
        self.attempts+=1
        if self.fail:raise OSError('injected signal failure')
        self.signals.append(sig);self.delivered.set()


def create(tmp_path, processes=None):
    values=iter(processes or [Process()])
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',
                    spawn=lambda *a,**kw:next(values),gate_factory=FakeAdmissionGate)
    # Fake group liveness and legacy-lock checks never concern a real process.
    manager._group_gone=lambda group:True
    manager._legacy_locks_clear=lambda *a,**kw:True
    return manager


def close(manager):
    if manager.log:manager.log.close()
    manager.motion_ownership.close_without_release()


def test_signal_reaches_registered_process_before_manager_lock_is_available(tmp_path):
    process=Process();manager=create(tmp_path,[process]);task=manager.start(REQUEST)
    outcomes=[];errors=[]
    def cancel():
        try:outcomes.append(manager.cancel(task['id']))
        except Exception as exc:errors.append(exc)
    try:
        with manager.lock:
            worker=threading.Thread(target=cancel);worker.start()
            assert process.delivered.wait(1),'cancel waited for the state I/O lock before signalling'
            assert worker.is_alive(),'receipt should still wait for state reconciliation'
            assert process.signals==[signal.SIGINT] and process.poll() is None
        worker.join(3)
        assert not worker.is_alive() and not errors and len(outcomes)==1
        assert outcomes[0]['state']=='cancelling' and outcomes[0].get('result') is None
        assert process.signals==[signal.SIGINT]
        manager.cancel(task['id']);assert process.signals==[signal.SIGINT]
    finally:close(manager)


def test_wrong_task_or_owner_cannot_use_fast_path(tmp_path):
    process=Process();manager=create(tmp_path,[process]);task=manager.start(REQUEST)
    try:
        with manager.lock:
            for task_id,nonce in [('other-task',None),(None,None),(task['id'],'B'*43)]:
                assert manager.signal_task_cancel(task_id,nonce) is None
        assert process.signals==[]
        with pytest.raises(Conflict):manager.cancel(task['id'],'B'*43)
        assert process.signals==[]
        assert manager.cancel_preparation() is False  # never a global active-task stop
    finally:close(manager)


def test_nonce_bound_registration_keeps_scoped_and_shared_operator_semantics(tmp_path):
    process=Process();manager=create(tmp_path,[process])
    import time
    task=manager.start(dict(REQUEST,owner_nonce='A'*43,start_deadline_monotonic_s=time.monotonic()+30))
    try:
        assert manager.signal_task_cancel(task['id'],'B'*43) is None
        assert process.signals==[]
        assert manager.signal_task_cancel(task['id'],'A'*43) is True
        assert manager.signal_task_cancel(task['id']) is True
        assert process.signals==[signal.SIGINT]
        manager.poll();assert manager.current['state']=='cancelling'
        assert manager.current.get('result') is None
    finally:close(manager)


def test_failed_signal_is_one_attempt_and_remains_visible_to_progress(tmp_path):
    process=Process();manager=create(tmp_path,[process]);task=manager.start(REQUEST);process.fail=True
    try:
        with pytest.raises(Conflict,match='未送达'):manager.cancel(task['id'])
        assert process.attempts==1 and process.signals==[]
        assert manager.current['state']=='cancelling' and not manager.current['cancel_requested']
        manager.poll();assert manager.current['state']=='cancelling'
        process.fail=False;reply=manager.cancel(task['id'])
        assert process.attempts==2 and process.signals==[signal.SIGINT]
        assert reply['cancel_requested'] is True and reply.get('result') is None
    finally:close(manager)


def test_state_write_failure_does_not_skip_or_repeat_the_signal(tmp_path):
    process=Process();manager=create(tmp_path,[process]);task=manager.start(REQUEST)
    manager._save=lambda:(_ for _ in ()).throw(OSError('injected write failure'))
    try:
        reply=manager.cancel(task['id'])
        assert process.signals==[signal.SIGINT]
        assert reply['record_persisted'] is False and reply['stopped_verified'] is None
        assert manager.recovery_error and manager.motion_ownership.inspect()['state']=='reserved'
    finally:close(manager)


def test_delayed_cancel_of_old_task_never_signals_new_task(tmp_path):
    old,new=Process(931234),Process(931235)
    manager=create(tmp_path,[old,new]);task=manager.start(REQUEST);errors=[]
    def cancel():
        try:manager.cancel(task['id'])
        except Exception as exc:errors.append(exc)
    try:
        with manager.lock:
            worker=threading.Thread(target=cancel);worker.start()
            assert old.delivered.wait(1)
            directory=Path(manager.current['directory']);directory.mkdir(parents=True)
            (directory/'result.json').write_text(json.dumps({'task_id':task['id'],
                'error':None,'returned':True,'stopped_verified':True,'photo':None}))
            old.code=0;manager.poll()
            assert manager.process is None
            next_task=manager.start(dict(REQUEST,request_id='cancel-delivery-2'))
            assert next_task['id']!=task['id'] and manager.process is new
        worker.join(3)
        assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
        assert old.signals==[signal.SIGINT] and new.signals==[]
        assert manager.current['id']==next_task['id'] and not manager.current['cancel_requested']
    finally:close(manager)


def test_shutdown_requests_signal_before_waiting_for_state_lock(tmp_path):
    process=Process();manager=create(tmp_path,[process]);task=manager.start(REQUEST);errors=[]
    def shutdown():
        try:manager.shutdown()
        except Exception as exc:errors.append(exc)
    try:
        with manager.lock:
            worker=threading.Thread(target=shutdown);worker.start()
            assert process.delivered.wait(1)
            assert manager.closing and worker.is_alive()
            assert process.signals==[signal.SIGINT]
            directory=Path(manager.current['directory']);directory.mkdir(parents=True)
            (directory/'result.json').write_text(json.dumps({'task_id':task['id'],
                'error':'inert fixture ended','returned':False,'stopped_verified':False,'photo':None}))
            process.code=0
        worker.join(3)
        assert not worker.is_alive() and not errors
        assert manager.current['result']['stopped_verified'] is False
        assert manager.motion_ownership.inspect()['state']=='reserved'
    finally:close(manager)
