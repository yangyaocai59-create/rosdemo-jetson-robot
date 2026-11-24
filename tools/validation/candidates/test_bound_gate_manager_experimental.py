"""Real inert subprocesses only. No ROS, devices, or motor commands."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'tasks'))
from task_manager import Conflict, Manager

NONCE = 'A' * 43
REQUEST = {'task':'find_bottle', 'allow_motion':True, 'request_id':'gate-integration-1', 'owner_nonce':NONCE}


def fixture(tmp_path, spawn=subprocess.Popen, seconds=5):
    launcher = tmp_path/'inert_launcher'
    marker = tmp_path/'ran'
    launcher.write_text('#!/bin/bash\nprintf ran > "$ROSDEMO_INERT_MARKER"\n')
    manager = Manager(tmp_path/'state', tmp_path/'photos', launcher, spawn=spawn)
    req = dict(REQUEST, start_deadline_monotonic_s=time.monotonic()+seconds)
    return manager, req, marker


def cleanup(manager):
    if manager.process is not None:
        try: manager.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            manager.process.kill();manager.process.wait(timeout=3)
    if manager.log is not None: manager.log.close()
    manager.motion_ownership.close_without_release()


def test_bound_gate_grants_only_after_persisted_owner(tmp_path, monkeypatch):
    manager, req, marker = fixture(tmp_path)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    observed=[]
    original_event=manager._event
    def event(code, message):
        if code=='task_prepared':
            observed.append((marker.exists(), manager.motion_ownership.inspect()['record']['phase']))
        return original_event(code,message)
    manager._event=event
    try:
        manager.start(req)
        assert manager.process.wait(timeout=3)==0
        assert marker.read_text()=='ran' and observed==[(False,'active')]
        codes=[row['code'] for row in manager.events]
        assert codes.index('task_prepared') < codes.index('task_started')
    finally: cleanup(manager)


def test_bound_gate_revokes_while_popen_has_created_child_but_is_blocked(tmp_path, monkeypatch):
    created, release, children, errors = threading.Event(), threading.Event(), [], []
    def delayed_popen(*args,**kwargs):
        child=subprocess.Popen(*args,**kwargs);children.append(child);created.set()
        assert release.wait(3)
        return child
    manager, req, marker = fixture(tmp_path, delayed_popen)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    def submit():
        try:manager.start(req)
        except BaseException as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    try:
        assert created.wait(3)
        assert not marker.exists()
        assert manager.cancel_preparation(req['request_id'],'B'*43) is False
        assert manager.cancel_preparation(req['request_id'],NONCE) is True
        assert children[0].wait(timeout=3)!=0
        assert not marker.exists()
    finally:
        release.set();worker.join(3);cleanup(manager)
    assert not worker.is_alive() and not marker.exists()
    assert manager.motion_ownership.inspect()['state']=='reserved'


def test_cancel_during_persistence_prevents_permit(tmp_path, monkeypatch):
    ready, release, errors = threading.Event(), threading.Event(), []
    manager, req, marker=fixture(tmp_path)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    original_event=manager._event
    def event(code,message):
        if code=='task_prepared':
            ready.set();assert release.wait(3)
        return original_event(code,message)
    manager._event=event
    def submit():
        try:manager.start(req)
        except BaseException as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    try:
        assert ready.wait(3)
        assert manager.cancel_preparation(req['request_id'],NONCE) is True
        assert not marker.exists()
    finally:
        release.set();worker.join(3);cleanup(manager)
    assert not worker.is_alive() and not marker.exists()
    assert not any(row['code']=='task_started' for row in manager.events)


def test_unbound_path_does_not_use_gate(tmp_path):
    calls=[]
    class Fake:
        pid=932812
        def poll(self):return None
    def fake(*a,**kw):calls.append((a,kw));return Fake()
    manager, req, _=fixture(tmp_path,fake)
    req.pop('owner_nonce');req.pop('start_deadline_monotonic_s')
    try:
        manager.start(req)
        assert len(calls)==1 and 'pass_fds' not in calls[0][1]
        assert calls[0][0][0][2]=='search'
    finally:
        if manager.log:manager.log.close()
        manager.motion_ownership.close_without_release()


def test_deadline_expires_while_created_child_waits(tmp_path, monkeypatch):
    created, release, children, errors = threading.Event(), threading.Event(), [], []
    def delayed(*args, **kwargs):
        child=subprocess.Popen(*args,**kwargs);children.append(child);created.set()
        assert release.wait(3)
        return child
    manager,req,marker=fixture(tmp_path,delayed,seconds=.4)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    def submit():
        try:manager.start(req)
        except BaseException as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    try:
        assert created.wait(2)
        assert children[0].wait(timeout=2)==124
        assert not marker.exists()
    finally:
        release.set();worker.join(3);cleanup(manager)
    assert not worker.is_alive() and not marker.exists()
    assert manager.motion_ownership.inspect()['state']=='reserved'
    assert not (manager.current.get('result') or {}).get('stopped_verified')
    assert not any(row['code']=='task_started' for row in manager.events)


def test_shutdown_revokes_pending_gate_before_spawn_returns(tmp_path, monkeypatch):
    created,release,children,errors=threading.Event(),threading.Event(),[],[]
    def delayed(*args,**kwargs):
        child=subprocess.Popen(*args,**kwargs);children.append(child);created.set()
        assert release.wait(3)
        return child
    manager,req,marker=fixture(tmp_path,delayed)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    def submit():
        try:manager.start(req)
        except BaseException as exc:errors.append(exc)
    worker=threading.Thread(target=submit);worker.start()
    assert created.wait(2)
    shutdown=threading.Thread(target=manager.shutdown);shutdown.start()
    try:
        assert children[0].wait(timeout=2)!=0
        assert not marker.exists()
    finally:
        release.set();worker.join(3);shutdown.join(3);cleanup(manager)
    assert not worker.is_alive() and not shutdown.is_alive() and not marker.exists()


def test_spawn_failure_retains_conservative_owner_without_execution(tmp_path,monkeypatch):
    def fail(*args,**kwargs):raise OSError('injected spawn failure')
    manager,req,marker=fixture(tmp_path,fail)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    try:
        with pytest.raises(OSError):manager.start(req)
        assert not marker.exists()
        assert manager.motion_ownership.inspect()['state']=='reserved'
        assert manager.current['state']=='interrupted'
        assert not (manager.current.get('result') or {}).get('stopped_verified')
    finally:cleanup(manager)


def test_test_gate_injection_disallowed_with_real_popen(tmp_path):
    with pytest.raises(ValueError):
        Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'launcher',gate_factory=lambda *a,**k:None)


def test_parent_crash_before_spawn_returns_cannot_release_permit(tmp_path):
    # A separate manager process starts an inert child and blocks before Popen
    # returns. Killing that parent closes the only permit writer.
    launcher=tmp_path/'launcher';marker=tmp_path/'marker';entered=tmp_path/'entered'
    launcher.write_text('#!/bin/bash\nprintf ran > "$TEST_MARKER"\n')
    script=r'''
import os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from task_manager import Manager
root,launcher,entered=map(Path,sys.argv[2:5])
def delayed(*args,**kwargs):
 child=subprocess.Popen(*args,**kwargs)
 entered.write_text(str(child.pid))
 while True:time.sleep(.1)
manager=Manager(root/'state',root/'photos',launcher,spawn=delayed)
manager.start({'task':'find_bottle','allow_motion':True,'request_id':'crash-test-request',
 'owner_nonce':'A'*43,'start_deadline_monotonic_s':time.monotonic()+4})
'''
    env=dict(os.environ,TEST_MARKER=str(marker))
    parent=subprocess.Popen([sys.executable,'-c',script,str(Path(__file__).resolve().parents[2]/'tasks'),
        str(tmp_path),str(launcher),str(entered)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+3
        while not entered.exists() and parent.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert entered.exists() and not marker.exists()
        parent.kill();parent.wait(timeout=3)
        time.sleep(.2)
        assert not marker.exists()
        # The persisted lease remains conservative; no automatic replay.
        restored=Manager(tmp_path/'state',tmp_path/'photos',launcher)
        assert restored.motion_ownership.inspect()['state']=='reserved'
        assert restored.current['state']=='interrupted'
    finally:
        if parent.poll() is None:parent.kill();parent.wait(timeout=3)
        parent.stdout.close();parent.stderr.close()


def test_deadline_during_prepared_event_never_announces_start(tmp_path,monkeypatch):
    manager,req,marker=fixture(tmp_path,seconds=.4)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    original=manager._event
    def slow(code,message):
        if code=='task_prepared':time.sleep(.6)
        return original(code,message)
    manager._event=slow
    try:
        with pytest.raises(Conflict,match='许可未确认'):manager.start(req)
        assert manager.process.wait(timeout=3)!=0
        assert not marker.exists()
        codes=[row['code'] for row in manager.events]
        assert 'task_prepared' in codes and 'task_started' not in codes
        assert manager.motion_ownership.inspect()['state']=='reserved'
        assert not (manager.current.get('result') or {}).get('stopped_verified')
    finally:cleanup(manager)


def test_event_write_failure_after_permit_requests_stop_without_releasing_owner(tmp_path,monkeypatch):
    manager,req,marker=fixture(tmp_path)
    monkeypatch.setenv('ROSDEMO_INERT_MARKER',str(marker))
    original=manager._event
    def fail_after_grant(code,message):
        if code=='task_started':raise OSError('injected post-permit disk failure')
        return original(code,message)
    manager._event=fail_after_grant
    try:
        with pytest.raises(OSError):manager.start(req)
        assert manager.current['state']=='cancelling'
        assert manager.current['cancel_requested'] is True
        assert manager.motion_ownership.inspect()['state']=='reserved'
        assert not (manager.current.get('result') or {}).get('stopped_verified')
    finally:cleanup(manager)
