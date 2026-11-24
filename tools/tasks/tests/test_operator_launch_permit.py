"""Production Manager launch barrier, temporary inert shell commands only.

Fixtures write marker files. They never import ROS, contact services, or access
robot devices. A signal/exit is never asserted to be physical stop evidence.
"""
import ast
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS/'tasks'))
from task_manager import Manager, Conflict
from framework.launch_permit import LaunchPermit

REQUEST = {'task':'find_bottle', 'allow_motion':True, 'request_id':'plain-operator-request'}


def create(tmp_path, **kwargs):
    marker=tmp_path/'marker'
    script=tmp_path/'inert_launcher.sh'
    script.write_text('#!/bin/bash\nprintf done > "$FIXTURE_MARKER"\n')
    manager=Manager(tmp_path/'state',tmp_path/'photos',script,**kwargs)
    return manager,marker


def finish(manager):
    if manager.process is not None:
        try:manager.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            # Only the exact temporary process this test created; never use
            # a system-wide kill or signal an unrelated process group.
            manager.process.terminate();manager.process.wait(timeout=3)
    if manager.log:manager.log.close()
    manager.motion_ownership.close_without_release()


def test_supported_real_spawner_uses_barrier_and_registers_before_exec(tmp_path,monkeypatch):
    manager,marker=create(tmp_path);monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    event=manager._event;states=[]
    def observe(code,message):
        if code=='task_prepared':
            assert not marker.exists()
            assert manager.preparation_gate is not None
            assert manager.preparation_gate.state=='pending'
            entry=manager.motion_ownership.inspect()['record']
            assert entry['phase']=='active' and entry['process_group']==manager.process.pid
            states.append(code)
        return event(code,message)
    manager._event=observe
    try:
        assert manager.preexec_gate is True
        response=manager.start(REQUEST)
        assert response['duplicate'] is False and states==['task_prepared']
        assert manager.current['launch_state']=='permit_granted'
        assert manager.process.wait(timeout=4)==0 and marker.read_text()=='done'
        assert manager.current.get('stopped_verified') is not True
        assert manager.motion_ownership.inspect()['state']=='reserved'
    finally:finish(manager)


def test_cancellation_while_popen_adapter_blocks_prevents_launcher_exec(tmp_path,monkeypatch):
    entered,release=threading.Event(),threading.Event();children=[];errors=[]
    def slow_spawn(*args,**kwargs):
        child=subprocess.Popen(*args,**kwargs);children.append(child);entered.set()
        assert release.wait(4)
        return child
    manager,marker=create(tmp_path,spawn=slow_spawn,preexec_gate=True)
    monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    def submit():
        try:manager.start(REQUEST)
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    try:
        assert entered.wait(3) and not marker.exists()
        assert manager.cancel_preparation(REQUEST['request_id']) is True
        assert children[0].wait(timeout=3)!=0
        assert not marker.exists() and worker.is_alive()
    finally:
        release.set();worker.join(5);finish(manager)
    assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
    assert manager.current['launch_state']=='permit_not_granted'
    assert manager.current.get('stopped_verified') is not True
    assert manager.motion_ownership.inspect()['state']=='reserved'


def test_prepared_record_failure_does_not_release_permit(tmp_path,monkeypatch):
    manager,marker=create(tmp_path);monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    event=manager._event
    def fail(code,message):
        if code=='task_prepared':raise OSError('injected persistence failure')
        return event(code,message)
    manager._event=fail
    try:
        with pytest.raises(OSError,match='persistence failure'):manager.start(REQUEST)
        assert manager.process.wait(timeout=4)!=0
        assert not marker.exists()
        assert manager.current['launch_state']=='permit_not_granted'
        assert manager.motion_ownership.inspect()['state']=='reserved'
    finally:finish(manager)


def test_cancel_after_grant_is_not_claimed_to_revoke_execution_or_prove_stop(tmp_path,monkeypatch):
    manager,marker=create(tmp_path);monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    event=manager._event;cancelled=[]
    def after_grant(code,message):
        if code=='task_started':
            deadline=time.monotonic()+3
            while not marker.exists() and time.monotonic()<deadline:time.sleep(.01)
            assert marker.exists(),'inert launcher did not execute after grant'
            assert manager.preparation_gate.state=='granted'
            cancelled.append(manager.cancel_preparation(REQUEST['request_id']))
        return event(code,message)
    manager._event=after_grant
    try:
        manager.start(REQUEST)
        assert cancelled==[True] and marker.exists()
        assert manager.current['state']=='cancelling'
        assert manager.current.get('stopped_verified') is not True
        assert manager.motion_ownership.inspect()['state']=='reserved'
    finally:finish(manager)


def test_gate_expiry_is_conservative_and_does_not_start_launcher(tmp_path,monkeypatch):
    manager,marker=create(tmp_path);monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    event=manager._event
    def expire(code,message):
        if code=='task_prepared':
            # Exercise the actual local deadline without a 30-second sleep.
            manager.preparation_gate.deadline_ns=time.monotonic_ns()-1
        return event(code,message)
    manager._event=expire
    try:
        with pytest.raises(Conflict,match='许可未确认'):manager.start(REQUEST)
        assert manager.process.wait(timeout=4)!=0 and not marker.exists()
        assert manager.current['launch_state']=='permit_not_granted'
        assert manager.motion_ownership.inspect()['state']=='reserved'
    finally:finish(manager)


def test_mapping_uses_same_barrier_and_fixed_mapping_arguments(tmp_path,monkeypatch):
    manager,marker=create(tmp_path);monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    request=dict(REQUEST,task='map_room',new_map_confirmed=True,
                 mapping={'mode':'rectangle','forward':6,'left':1,'right':9})
    event=manager._event
    def observe(code,message):
        if code=='task_prepared':
            argv=manager.preparation_gate.argv
            assert argv[2]=='mapping-adapter'
            assert argv[-6::2]==('--forward','--left','--right')
            assert [float(v) for v in argv[-5::2]]==[6.,1.,9.]
            assert not marker.exists()
        return event(code,message)
    manager._event=observe
    try:
        manager.start(request)
        assert manager.process.wait(timeout=4)==0 and marker.exists()
    finally:finish(manager)


def test_server_explicitly_requires_supported_barrier():
    tree=ast.parse((TOOLS/'tasks'/'server.py').read_text())
    calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call)
           and isinstance(n.func,ast.Name) and n.func.id=='Manager']
    assert len(calls)==1
    assert any(k.arg=='preexec_gate' and isinstance(k.value,ast.Constant)
               and k.value.value is True for k in calls[0].keywords)


def test_plain_fake_spawner_requires_explicit_gate_opt_in(tmp_path):
    manager,_=create(tmp_path,spawn=lambda *a,**kw:None)
    assert manager.preexec_gate is False
    manager.motion_ownership.close_without_release()
    with pytest.raises(ValueError,match='boolean'):
        Manager(tmp_path/'bad',tmp_path/'photos',tmp_path/'launcher',preexec_gate='false')


def test_cancel_while_prepared_persistence_blocks_never_executes_task(tmp_path,monkeypatch):
    entered,release=threading.Event(),threading.Event();errors=[]
    manager,marker=create(tmp_path);monkeypatch.setenv('FIXTURE_MARKER',str(marker))
    event=manager._event
    def block(code,message):
        if code=='task_prepared':
            entered.set();assert release.wait(4)
        return event(code,message)
    manager._event=block
    def submit():
        try:manager.start(REQUEST)
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    try:
        assert entered.wait(3)
        assert manager.cancel_preparation(REQUEST['request_id']) is True
        assert manager.process.wait(timeout=3)!=0 and not marker.exists()
        assert worker.is_alive()
    finally:
        release.set();worker.join(5);finish(manager)
    assert not worker.is_alive() and len(errors)==1 and isinstance(errors[0],Conflict)
    assert manager.current['launch_state']=='permit_not_granted'
    assert manager.motion_ownership.inspect()['state']=='reserved'
