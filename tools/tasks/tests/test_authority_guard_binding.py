"""Real Manager/permit + pure Authority + inert child. No ROS or hardware."""
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest
TOOLS=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(TOOLS));sys.path.insert(0,str(TOOLS/'tasks'))
from task_manager import Manager,Conflict
from authority_guard import ManagerAuthorityGuard
from framework.motion_authority import MotionAuthority
from framework.authority_protocol import AuthorityError
from framework.execution_health import ExecutionHealthChannel

REQUEST=dict(task='find_bottle',allow_motion=True,request_id='authority-request1')


def fixture(tmp_path,monkeypatch,output_ready=True):
    authority=MotionAuthority('manager-fixture','boot')
    authority.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    context=dict(robot_id='manager-fixture',boot_id='boot',service_generation='manager',
                 localization_epoch='epoch',release_id='release',policy_digest='policy')
    def output():return dict(ready=output_ready,authority_generation=authority.generation,
        boot_id='boot',publisher_endpoint='fake-final-output',received_monotonic_s=time.monotonic())
    guard=ManagerAuthorityGuard(authority,context_supplier=lambda:dict(context),source_supplier=lambda:'producer',
                                output_supplier=output,handoff_supplier=lambda *args:None)
    marker=tmp_path/'executed';script=tmp_path/'inert.sh'
    script.write_text('#!/bin/bash\nprintf done > "$GUARD_FIXTURE_MARKER"\n')
    monkeypatch.setenv('GUARD_FIXTURE_MARKER',str(marker))
    manager=Manager(tmp_path/'state',tmp_path/'photos',script,preflight=lambda _:dict(ready=True),execution_guard=guard)
    return authority,guard,context,manager,marker


def close(manager):
    if manager.process is not None:
        try:manager.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            manager.process.terminate();manager.process.wait(timeout=2)
    if manager.log:manager.log.close()
    manager.motion_ownership.close_without_release()


def test_supported_manager_prepares_lease_before_permit_without_activating(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    event=m._event
    def record(code,message):
        if code=='task_prepared':
            assert a.state=='RESERVED' and not marker.exists()
        return event(code,message)
    m._event=record
    try:
        result=m.start(REQUEST)
        assert m.process.wait(timeout=2)==0 and marker.exists()
        assert g.task_id==result['id'] and a.state=='RESERVED'
        status=m.status()['execution_authority']
        assert status['lease_secret_exposed'] is False and status['stopped_verified'] is None
    finally:close(m)


def test_unverified_final_output_prevents_any_launcher_exec(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch,False)
    try:
        with pytest.raises(AuthorityError):m.start(REQUEST)
        assert m.process is None and not marker.exists() and a.state=='IDLE'
    finally:close(m)


def test_manager_binds_inherited_health_to_registered_child_without_self_grant(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    g.health_channel_factory=lambda r:ExecutionHealthChannel(task_id=r['task_id'],context_digest=r['context_digest'],source_session=r['source_session'])
    worker=tmp_path/'health_worker.py'
    worker.write_text('import os,sys,time\nsys.path.insert(0,'+repr(str(TOOLS))+')\n'
        'from framework.execution_health import ExecutionHealthSender\n'
        'sender=ExecutionHealthSender.from_fd(int(os.environ["ROSDEMO_EXECUTOR_HEALTH_FD"]),expected_task_id=os.environ["ROSDEMO_TASK_ID"])\n'
        'sender.report("READY_PAUSED",ready=True)\ntime.sleep(5)\n')
    m.launcher.write_text('#!/bin/bash\nexec /usr/bin/python3 '+repr(str(worker))+'\n')
    try:
        task=m.start(REQUEST)['id'];deadline=time.monotonic()+2;sample=None
        while time.monotonic()<deadline:
            sample=g.poll_execution_health(task)
            if sample is not None:break
            time.sleep(.005)
        assert sample['source_pid']==m.process.pid and sample['task_id']==task
        assert a.state=='RESERVED' and 'lease_id' not in sample
        m.signal_task_cancel(task)
        assert a.state=='DRAINING'
        with pytest.raises(AuthorityError):g.poll_execution_health(task)
    finally:close(m)


def test_cancel_before_spawn_closes_manager_owned_channel_duplicate(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    g.health_channel_factory=lambda r:ExecutionHealthChannel(task_id=r['task_id'],context_digest=r['context_digest'],source_session=r['source_session'])
    original=g.child_context;descriptors=[]
    def cancelled(task):
        value=original(task);descriptors.extend(value['pass_fds']);m.preparation_cancel.set();return value
    g.child_context=cancelled
    try:
        with pytest.raises(Conflict):m.start(REQUEST)
        assert m.process is None and not marker.exists() and a.state=='DRAINING'
        assert descriptors
        with pytest.raises(OSError):os.fstat(descriptors[0])
    finally:close(m)


def test_epoch_change_after_prepared_rejects_grant(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    event=m._event
    def record(code,message):
        if code=='task_prepared':context['localization_epoch']='new-epoch'
        return event(code,message)
    m._event=record
    try:
        with pytest.raises(AuthorityError):m.start(REQUEST)
        m.process.wait(timeout=2)
        assert not marker.exists() and a.state=='DRAINING'
        assert m.motion_ownership.inspect()['state']=='reserved'
    finally:close(m)


def test_cancel_revokes_before_signal_and_wrong_task_does_not_revoke(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    try:
        task=m.start(REQUEST)['id']
        assert m.signal_task_cancel('other') is None and a.state=='RESERVED'
        signal_process=m.process.send_signal;observed=[]
        def send(sig):
            observed.append(a.state);return signal_process(sig)
        m.process.send_signal=send
        m.signal_task_cancel(task)
        assert observed==['DRAINING']
    finally:close(m)


def test_authority_revoke_error_does_not_skip_signal_but_blocks_new_tasks(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    try:
        task=m.start(REQUEST)['id'];called=[]
        g.revoke=lambda _:(_ for _ in ()).throw(RuntimeError('IPC fixture failure'))
        m.process.send_signal=lambda sig:called.append(sig)
        assert m.signal_task_cancel(task) is True and called
        assert m.execution_guard_error=='AUTHORITY_REVOKE_UNCONFIRMED'
        with pytest.raises(Conflict):m.ensure_accepting()
    finally:close(m)


def test_stopped_result_alone_never_releases_new_authority(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    try:
        task=m.start(REQUEST)['id']
        m.process.wait(timeout=2)
        # Directly exercise the release boundary with a caller-reported stop.
        m.process=None;m.current['result']={'stopped_verified':True,'cleanup_errors':[]}
        m._group_gone=lambda _:True;m._legacy_motion_locks_free=lambda **kwargs:True
        m._release_owner_if_safe()
        assert a.state=='DRAINING' and m.motion_ownership.inspect()['state']=='reserved'
    finally:close(m)


def test_guard_requires_supported_gate_and_cannot_come_from_http_payload(tmp_path):
    with pytest.raises(ValueError):Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'inert',
        spawn=lambda *args,**kwargs:None,preexec_gate=False,execution_guard=object())


def test_blocked_guard_preparation_does_not_block_cancel_or_late_exec(tmp_path,monkeypatch):
    import threading
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    entered=threading.Event();release=threading.Event();errors=[]
    original=g.output_supplier
    def output():entered.set();release.wait(2);return original()
    g.output_supplier=output
    def start():
        try:m.start(REQUEST)
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=start);worker.start()
    try:
        assert entered.wait(1)
        # This returns while the trusted supplier is still stalled.
        assert m.cancel_preparation(REQUEST['request_id'])
        release.set();worker.join(timeout=2)
        assert not worker.is_alive() and errors and not marker.exists()
        assert m.process is None and a.state=='IDLE'
    finally:release.set();worker.join(timeout=2);close(m)


def test_blocked_prepermit_observation_keeps_cancel_path_available(tmp_path,monkeypatch):
    import threading
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    entered=threading.Event();release=threading.Event();errors=[];count=[0]
    original=g.output_supplier
    def output():
        count[0]+=1
        if count[0]==2:entered.set();release.wait(2)
        return original()
    g.output_supplier=output
    def start():
        try:m.start(REQUEST)
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=start);worker.start()
    try:
        assert entered.wait(1)
        assert m.cancel_preparation(REQUEST['request_id'])
        assert a.state=='DRAINING'
        release.set();worker.join(timeout=2)
        assert not worker.is_alive() and errors and not marker.exists()
    finally:release.set();worker.join(timeout=2);close(m)


def complete_evidence(authority):
    now=[time.monotonic()]
    authority.clock=lambda:now[0]
    def collect(task,requested):
        now[0]=max(now[0],requested+.8)
        return dict(task_id=task,handoff_requested_monotonic_s=requested,new_goals_disabled=True,heartbeat_disabled=True,
            goal=dict(issued=False,pending_acceptance=False),
            supervisor=dict(pause_acknowledged=True,enabled=False,received_monotonic_s=now[0]),
            wheels=[dict(received_monotonic_s=now[0]-.6+.1*i,velocity=[0,0,0,0]) for i in range(7)],
            executor_exited=True,process_group_gone=True,legacy_locks_free=True)
    return collect


def terminal_fixture(m):
    m.process.wait(timeout=2);m.process=None
    m.current['result']={'stopped_verified':True,'cleanup_errors':[]}
    m._group_gone=lambda _:True;m._legacy_motion_locks_free=lambda **kwargs:True


def test_legacy_release_write_failure_does_not_free_global_authority(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    try:
        m.start(REQUEST);terminal_fixture(m);g.handoff_supplier=complete_evidence(a)
        def failed(**kwargs):raise OSError('fixture fsync failure')
        m.motion_ownership.release=failed
        with pytest.raises(OSError):m._release_owner_if_safe()
        assert a.state=='DRAINING' and a.owner is not None and g.receipt is not None
    finally:close(m)


def test_global_release_is_committed_only_after_legacy_release(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    try:
        m.start(REQUEST);terminal_fixture(m);g.handoff_supplier=complete_evidence(a)
        original=g.commit_release;observed=[]
        def commit(task):
            assert m.motion_ownership.inspect()['state']=='free'
            assert a.state=='DRAINING'
            observed.append(task);return original(task)
        g.commit_release=commit
        m._release_owner_if_safe()
        assert observed and a.state=='IDLE' and g.receipt is None
    finally:close(m)


def test_uncertain_global_commit_keeps_maintenance_even_if_legacy_free(tmp_path,monkeypatch):
    a,g,context,m,marker=fixture(tmp_path,monkeypatch)
    try:
        m.start(REQUEST);terminal_fixture(m);g.handoff_supplier=complete_evidence(a)
        g.commit_release=lambda _:False
        m._release_owner_if_safe()
        assert m.motion_ownership.inspect()['state']=='free' and a.state=='DRAINING'
        assert m.execution_guard_error=='AUTHORITY_HANDOFF_UNCONFIRMED'
        with pytest.raises(Conflict):m.ensure_accepting()
    finally:close(m)
