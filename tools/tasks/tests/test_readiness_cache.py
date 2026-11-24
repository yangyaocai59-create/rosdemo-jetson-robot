"""Readiness cache races with fake probes only; no hardware or ROS processes."""
import json
import os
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
from server import ReadinessCache


def test_late_probe_cannot_restore_old_or_transition_state():
    cache = ReadinessCache()
    old_generation = cache.probe_generation()
    assert cache.publish({'ready': True, 'value': 'old'}, old_generation)
    entered, finish_probe = threading.Event(), threading.Event()
    def late_probe():
        generation = cache.probe_generation()
        entered.set()
        assert finish_probe.wait(3)
        assert not cache.publish({'ready': True, 'value': 'late'}, generation)
    thread = threading.Thread(target=late_probe)
    thread.start()
    assert entered.wait(3)
    with pytest.raises(RuntimeError):
        with cache.transition():
            assert cache.read() == {}
            during = cache.probe_generation()
            assert not cache.publish({'ready': True, 'value': 'during'}, during)
            raise RuntimeError('partial transition failure')
    finish_probe.set()
    thread.join(3)
    assert not thread.is_alive()
    assert cache.read() == {}
    assert cache.publish({'ready': True, 'value': 'new'}, cache.probe_generation())
    assert cache.read()['value'] == 'new'


def test_overlapping_transitions_never_publish_intermediate_probe():
    cache = ReadinessCache()
    with cache.transition():
        with cache.transition():
            generation = cache.probe_generation()
            assert not cache.publish({'ready': True}, generation)
        assert not cache.publish({'ready': True}, cache.probe_generation())
    assert not cache.publish({'ready': True}, generation)
    assert cache.read() == {}


def test_slow_historical_diagnostics_do_not_block_transition():
    cache = ReadinessCache()
    entered, unblock, transitioned = threading.Event(), threading.Event(), threading.Event()
    def slow_diagnostic(_):
        entered.set()
        assert unblock.wait(3)
    def probe():
        cache.publish({'ready': False}, cache.probe_generation(), slow_diagnostic)
    worker = threading.Thread(target=probe)
    worker.start()
    assert entered.wait(3)
    def switch():
        with cache.transition():
            assert cache.read() == {}
            transitioned.set()
    switcher = threading.Thread(target=switch)
    switcher.start()
    try:
        assert transitioned.wait(1), 'historical diagnostic blocked state invalidation'
    finally:
        unblock.set()
        worker.join(3)
        switcher.join(3)
    assert not worker.is_alive() and not switcher.is_alive()
    assert cache.read() == {}


CHILD = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, os.environ['TEST_TASK_DIR'])
import server
class FakeRuntime:
 def __init__(self, root, launcher, probe):
  self.mode='localization';self.children={};self.probe=probe
 def status(self):return {'mode':self.mode,'state':'services_started','components':{},'external_processes':[]}
 def switch(self, mode, **kwargs):
  # Emulate a successful internal startup probe followed by a partial failure.
  assert self.probe('return_home')['ready'] is True
  raise RuntimeError('fake transition failed after changing components')
 def external(self):return []
 def cancel_startup(self):return False
 def close(self):pass
server.Runtime=FakeRuntime
real_run=server.subprocess.run
def fake_run(command, *args, **kwargs):
 if isinstance(command,list) and 'preflight' in command:
  class Result:
   returncode=0
   stdout=json.dumps({'ready':True,'issues':[],'task':command[-1],'checked_unix_s':time.time(),'motion_submitted':False})
  return Result()
 return real_run(command,*args,**kwargs)
server.subprocess.run=fake_run
server.main()
'''


def test_failed_runtime_switch_invalidates_previous_and_internal_checks(tmp_path):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, TEST_TASK_DIR=str(Path(__file__).resolve().parents[1]))
    proc = subprocess.Popen([sys.executable, '-c', CHILD, '--host', '127.0.0.1',
                             '--port', str(port), '--state-dir', str(tmp_path/'state')],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(url, timeout=.2):
                    break
            except OSError:
                time.sleep(.05)
        token = (tmp_path/'state'/'access_token').read_text()
        headers = {'Authorization': 'Bearer '+token, 'Content-Type': 'application/json'}
        def request(path, body=None):
            data = None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(url+'/api/v1/'+path, headers=headers, data=data)
            with urllib.request.urlopen(req, timeout=3) as response:
                return json.load(response)
        assert request('preflight', {'task':'return_home'})['ready'] is True
        assert request('runtime')['readiness']['state'] == 'ready'
        with pytest.raises(urllib.error.HTTPError) as exc:
            request('runtime/mode', {'mode':'search'})
        assert exc.value.code == 409
        assert request('runtime')['readiness']['state'] == 'unchecked'
    finally:
        proc.terminate()
        proc.wait(timeout=12)
        proc.stderr.close()
