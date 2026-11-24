"""Offline storage fault injection: fake executor and temporary directories."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_manager as tm
from speech_output import SpeechOutput


class Process:
    pid = 987654
    def __init__(self):
        self.exit_code = None
        self.signals = []
    def poll(self):
        return self.exit_code
    def send_signal(self, value):
        self.signals.append(value)


def running(tmp_path):
    process = Process()
    manager = tm.Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'entry',
                         spawn=lambda *args, **kwargs: process,
                         preflight=lambda task: {'ready': True})
    manager._group_gone = lambda _: True
    manager._legacy_motion_locks_free = lambda **_: True
    task_id = manager.start({'task':'find_bottle','allow_motion':True,'request_id':'terminal-test-request'})['id']
    directory = Path(manager.current['directory'])
    directory.mkdir(parents=True)
    (directory/'result.json').write_text(json.dumps({'task_id':task_id,'stopped_verified':True,
                                                    'returned':False,'photo':None}))
    process.exit_code = 0
    return manager, process, task_id


def restart(tmp_path):
    return tm.Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'entry',
                      spawn=lambda *_a, **_k: pytest.fail('unexpected executor'))


def assert_maintenance(manager, tmp_path):
    assert manager.recovery_error['code'] == 'TASK_TERMINAL_WRITE_UNCERTAIN'
    assert manager.motion_ownership.inspect()['state'] == 'reserved'
    assert manager.motion_ownership.handle is not None
    assert manager.status()['maintenance_required'] is True
    manager.poll()
    assert manager.motion_ownership.inspect()['state'] == 'reserved'
    with pytest.raises(tm.Conflict):
        manager.start({'task':'find_bottle','allow_motion':True,'request_id':'another-request'})


def test_event_append_failure_preserves_marker_and_owner_across_restart(tmp_path, monkeypatch):
    manager, process, task_id = running(tmp_path)
    def fail(*_):
        raise OSError('event append failed')
    monkeypatch.setattr(tm, 'append_json', fail)
    try:
        with pytest.raises(OSError):
            manager.poll()
        assert_maintenance(manager, tmp_path)
        assert (tmp_path/'state'/'terminal_write_pending.json').is_file()
        restored = restart(tmp_path)
        assert restored.recovery_error['code'] == 'TASK_TERMINAL_WRITE_UNCERTAIN'
        assert restored.motion_ownership.inspect()['state'] == 'reserved'
        assert restored.status()['maintenance_required'] is True
    finally:
        manager.motion_ownership.close_without_release()


@pytest.mark.parametrize('after_replace', [False, True])
def test_manager_save_failure_after_event_preserves_uncertainty(tmp_path, monkeypatch, after_replace):
    manager, process, task_id = running(tmp_path)
    original = tm.write_json
    def fail(path, value):
        if Path(path).name == 'manager.json':
            if after_replace:
                original(path, value)
            raise OSError('manager save failure')
        return original(path, value)
    monkeypatch.setattr(tm, 'write_json', fail)
    try:
        with pytest.raises(OSError):
            manager.poll()
        assert_maintenance(manager, tmp_path)
        assert (tmp_path/'state'/'terminal_write_pending.json').exists()
        restored = restart(tmp_path)
        assert restored.recovery_error['code'] == 'TASK_TERMINAL_WRITE_UNCERTAIN'
        assert restored.motion_ownership.inspect()['state'] == 'reserved'
    finally:
        manager.motion_ownership.close_without_release()


@pytest.mark.parametrize('after_replace', [False, True])
def test_marker_write_failure_retains_owner_and_blocks_new_task(tmp_path, monkeypatch, after_replace):
    manager, process, task_id = running(tmp_path)
    original = tm.write_json
    def fail(path, value):
        if Path(path).name == 'terminal_write_pending.json':
            if after_replace:
                original(path, value)
            raise OSError('marker write failure')
        return original(path, value)
    monkeypatch.setattr(tm, 'write_json', fail)
    try:
        with pytest.raises(OSError):
            manager.poll()
        assert_maintenance(manager, tmp_path)
        # With no persisted marker, the pre-terminal state and motion owner
        # must still prevent automatic recovery on a subsequent restart.
        restored = restart(tmp_path)
        if after_replace:
            assert restored.recovery_error['code'] == 'TASK_TERMINAL_WRITE_UNCERTAIN'
        else:
            assert restored.current['state'] == 'interrupted'
        assert restored.motion_ownership.inspect()['state'] == 'reserved'
        receipt = manager.cancel(task_id)
        assert process.signals and receipt['cancel_requested'] is True
        assert receipt['stopped_verified'] is None
    finally:
        manager.motion_ownership.close_without_release()


def test_marker_delete_failure_after_success_keeps_maintenance(tmp_path, monkeypatch):
    manager, process, task_id = running(tmp_path)
    original = Path.unlink
    def fail(path, *args, **kwargs):
        if path.name == 'terminal_write_pending.json':
            raise OSError('marker delete failed')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'unlink', fail)
    try:
        with pytest.raises(OSError):
            manager.poll()
        assert_maintenance(manager, tmp_path)
        restored = restart(tmp_path)
        assert restored.current['state'] == 'finished'
        assert restored.recovery_error['code'] == 'TASK_TERMINAL_WRITE_UNCERTAIN'
        assert restored.motion_ownership.inspect()['state'] == 'reserved'
    finally:
        manager.motion_ownership.close_without_release()


def test_null_result_is_unknown_in_status(tmp_path):
    state = tmp_path/'state'
    state.mkdir()
    (state/'manager.json').write_text(json.dumps({'current':{'id':'test-task','state':'interrupted',
                                                           'task':'find_bottle','result':None}}))
    manager = restart(tmp_path)
    assert manager.status()['recoverable'] is False
    assert manager.status()['current']['result'] is None


def test_successful_terminal_commit_clears_marker_before_owner_release(tmp_path):
    manager, _, _ = running(tmp_path)
    manager.poll()
    assert manager.recovery_error is None
    assert not (tmp_path/'state'/'terminal_write_pending.json').exists()
    assert manager.current['state'] == 'finished'
    assert manager.motion_ownership.inspect()['state'] == 'free'
    assert restart(tmp_path).current['state'] == 'finished'


def test_failed_terminal_projection_and_cached_speech_preserve_raw_faults(tmp_path, monkeypatch):
    manager, _, task_id = running(tmp_path)
    manager._event('base_fault','已记录底盘故障，等待检查')
    original_write = tm.write_json
    def fail(path, value):
        if Path(path).name == 'manager.json':
            raise OSError('after event append')
        return original_write(path, value)
    monkeypatch.setattr(tm, 'write_json', fail)
    try:
        with pytest.raises(OSError):
            manager.poll()
        raw_terminal = manager.events[-1]
        assert raw_terminal['announcement']['task_state'] == 'finished'
        original_text = raw_terminal['text']
        assert original_text in (tmp_path/'state'/'events.jsonl').read_text()
        status = manager.status()
        assert status['maintenance_required'] and not status['recoverable']
        assert status['current']['terminal_record_unconfirmed'] is True
        assert status['current']['result'] is None and status['current']['outcome'] is None
        assert status['current']['lifecycle_contract']['automatic_stop_verified'] is False
        events = manager.event_list(0)
        assert any(row['code']=='base_fault' and row['text']=='已记录底盘故障，等待检查' for row in events)
        assert events[-1]['code']=='terminal_unconfirmed' and events[-1]['text'] != original_text
        assert manager.events[-1]['text'] == original_text
        output = SpeechOutput(manager, threading.Lock(), enabled=False)
        output.queue.last_sequence = raw_terminal['sequence']
        output.queue.pending = [raw_terminal]
        assert not output.still_current(raw_terminal)
        assert output.collect()
        assert output.queue.pending[0]['code']=='terminal_unconfirmed'
        assert output.still_current(output.queue.pending[0])
        restored = restart(tmp_path)
        assert restored.status()['current']['terminal_record_unconfirmed']
        assert restored.event_list(0)[-1]['code']=='terminal_unconfirmed'
        assert any(row['code']=='base_fault' for row in restored.event_list(0))
    finally:
        manager.motion_ownership.close_without_release()


def test_http_announcement_queue_is_reprojected_in_maintenance(tmp_path):
    script = r'''
import os,sys,time
from pathlib import Path
sys.path.insert(0,os.environ['TEST_TASK_DIR'])
import server
original_manager=server.Manager
class FakeManager(original_manager):
 def __init__(self,*a,**kw):
  a=(a[0],Path(os.environ['TEST_PHOTOS']),*a[2:]);super().__init__(*a,**kw)
  self.current={'id':'task-1','task':'find_bottle','state':'finished','result':{'returned':True,'stopped_verified':True}}
  self.recovery_error={'code':'TASK_TERMINAL_WRITE_UNCERTAIN','message':'pending'}
  self.uncertain_terminal_task_id='task-1'
 def shutdown(self):pass
server.Manager=FakeManager
original_queue=server.Queue
class SeededQueue(original_queue):
 def __init__(self):
  super().__init__();now=time.time()
  def event(seq,code,text,state):
   return {'sequence':seq,'task_id':'task-1','code':code,'text':text,'unix_s':now,
           'announcement':{'task_id':'task-1','task_state':state,'text':text,'priority':'normal','expires_unix_s':now+90}}
  self.pending=[event(1,'base_fault','故障记录','running'),event(2,'success','已完成返航','finished')]
  self.last_sequence=2
server.Queue=SeededQueue
server.main()
'''
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0));port=sock.getsockname()[1]
    env=dict(os.environ,TEST_TASK_DIR=str(Path(__file__).resolve().parents[1]),TEST_PHOTOS=str(tmp_path/'photos'))
    proc=subprocess.Popen([sys.executable,'-c',script,'--host','127.0.0.1','--port',str(port),
                           '--state-dir',str(tmp_path/'state')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+8
        while True:
            try:
                token=(tmp_path/'state'/'access_token').read_text().strip()
                request=urllib.request.Request(f'http://127.0.0.1:{port}/api/v1/announcements',headers={'Authorization':'Bearer '+token})
                with urllib.request.urlopen(request,timeout=.3) as response:body=json.load(response)
                break
            except (OSError, ValueError):
                if time.monotonic()>=deadline:
                    raise AssertionError('test HTTP server did not become ready')
                time.sleep(.05)
        assert body['events'][0]['text']=='故障记录'
        assert body['events'][1]['code']=='terminal_unconfirmed'
        assert '已完成返航' not in json.dumps(body,ensure_ascii=False)
        with urllib.request.urlopen(request,timeout=2) as response:second=json.load(response)
        assert second['events'][1]['code']=='terminal_unconfirmed'
    finally:
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()
