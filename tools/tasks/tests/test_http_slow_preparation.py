"""No ROS or motor process: HTTP must stay reachable during a slow probe."""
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


CHILD = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, os.environ['TEST_TASK_DIR'])
import server
OriginalManager = server.Manager
class SafeManager(OriginalManager):
 def __init__(self, *args, **kwargs):
  def deny(*_args, **_kwargs):
   Path(os.environ['TEST_DENIED_SPAWN']).write_text('called')
   raise AssertionError('test must never spawn a motion executor')
  kwargs['spawn'] = deny
  super().__init__(*args, **kwargs)
server.Manager = SafeManager
OriginalRuntime = server.Runtime
class SafeRuntime(OriginalRuntime):
 def cancel_startup(self):
  Path(os.environ['TEST_RUNTIME_CANCEL']).write_text('called')
  return True
server.Runtime = SafeRuntime
original_run = server.subprocess.run
def fake_run(command, *args, **kwargs):
 if isinstance(command, list) and 'preflight' in command:
  Path(os.environ['TEST_ENTERED']).write_text('ready')
  deadline = time.monotonic() + 12
  while not Path(os.environ['TEST_RELEASE']).exists() and time.monotonic() < deadline:
   time.sleep(.01)
  class Result:
   returncode = 0
   stdout = json.dumps({'ready': True, 'issues': [], 'motion_submitted': False})
  return Result()
 return original_run(command, *args, **kwargs)
server.subprocess.run = fake_run
server.main()
'''


def test_slow_preparation_does_not_block_http_accept_or_cancel(tmp_path):
    tasks = Path(__file__).resolve().parents[1]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, TEST_TASK_DIR=str(tasks), TEST_ENTERED=str(tmp_path/'entered'),
               TEST_RELEASE=str(tmp_path/'release'), TEST_DENIED_SPAWN=str(tmp_path/'spawned'),
               TEST_RUNTIME_CANCEL=str(tmp_path/'runtime-cancelled'))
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
        headers = {'Authorization':'Bearer '+token, 'Content-Type':'application/json'}
        outcome = []
        def submit():
            body = {'task':'map_room', 'allow_motion':True, 'new_map_confirmed':True,
                    'request_id':'test-slow-preparation-1'}
            req = urllib.request.Request(url+'/api/v1/tasks', headers=headers,
                                         data=json.dumps(body).encode())
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    outcome.append(response.status)
            except urllib.error.HTTPError as exc:
                outcome.append(exc.code)
        thread = threading.Thread(target=submit)
        thread.start()
        for _ in range(100):
            if (tmp_path/'entered').exists():
                break
            time.sleep(.05)
        assert (tmp_path/'entered').exists(), 'fake probe did not start'
        # A slow preflight must not hide the active reservation or block status.
        time.sleep(.7)
        start = time.monotonic()
        req = urllib.request.Request(url+'/api/v1/status', headers=headers)
        with urllib.request.urlopen(req, timeout=2) as response:
            status = json.load(response)
        assert status['preparation']['request_id'] == 'test-slow-preparation-1'
        assert status['preparation']['phase'] == 'preflight'
        assert status['preparation']['cancel_requested'] is False
        assert status['motion_ownership']['state'] == 'reserved'
        assert status['current'] is None
        assert time.monotonic()-start < 2
        req = urllib.request.Request(url+'/api/v1/requests/status?id=test-slow-preparation-1', headers=headers)
        try:
            urllib.request.urlopen(req, timeout=2)
            assert False, 'an unresolved request must not be reported as unaccepted'
        except urllib.error.HTTPError as exc:
            data = json.load(exc)
            assert exc.code == 503 and data['code'] == 'REQUEST_STATUS_UNCERTAIN'
            assert data['task_outcome'] == 'unknown'
            assert data['motion_submitted'] is None and data['stopped_verified'] is None
            assert '勿重复提交' in data['message']
        # A LAN client without the bearer token must not be able to cancel
        # the in-flight request, even while the manager is busy.
        unauthorized = urllib.request.Request(url+'/api/v1/preparation/cancel',
                       data=b'{"request_id":"test-slow-preparation-1"}')
        try:
            urllib.request.urlopen(unauthorized, timeout=2)
            assert False, 'unauthenticated cancellation must be rejected'
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
        with urllib.request.urlopen(urllib.request.Request(url+'/api/v1/status', headers=headers), timeout=2) as response:
            assert json.load(response)['preparation']['cancel_requested'] is False
        duplicate = {'task':'map_room', 'allow_motion':True, 'new_map_confirmed':True,
                     'request_id':'test-slow-preparation-1'}
        req = urllib.request.Request(url+'/api/v1/tasks', headers=headers,
                                     data=json.dumps(duplicate).encode())
        try:
            urllib.request.urlopen(req, timeout=2)
            assert False, 'a concurrent duplicate must not start another preparation'
        except urllib.error.HTTPError as exc:
            assert exc.code == 409
        request = urllib.request.Request(url+'/api/v1/preparation/cancel', headers=headers,
                   data=b'{"request_id":"test-slow-preparation-1"}')
        with urllib.request.urlopen(request, timeout=2) as response:
            result = json.load(response)
        assert result['task_preparation_cancel_requested'] is True
        assert result['runtime_preparation_cancel_requested'] is False
        assert not (tmp_path/'runtime-cancelled').exists(), 'scoped task cancel must not cancel unrelated runtime'
        assert result['cancel_is_stop_proof'] is False
        request = urllib.request.Request(url+'/api/v1/requests/revoke', headers=headers,
                   data=b'{"request_id":"test-slow-preparation-1"}')
        with urllib.request.urlopen(request, timeout=2) as response:
            revoked=json.load(response)
        assert revoked['revoked'] is True and revoked['accepted'] is False
        assert revoked['stopped_verified'] is None
        with urllib.request.urlopen(urllib.request.Request(url+'/api/v1/status', headers=headers), timeout=2) as response:
            assert json.load(response)['preparation']['cancel_requested'] is True
        (tmp_path/'release').write_text('released')
        thread.join(5)
        assert not thread.is_alive() and outcome == [409]
        assert not (tmp_path/'spawned').exists()
        req = urllib.request.Request(url+'/api/v1/tasks',headers=headers,data=json.dumps(duplicate).encode())
        try:
            urllib.request.urlopen(req,timeout=2)
            assert False, 'a delayed retry must stay revoked'
        except urllib.error.HTTPError as exc:
            assert exc.code == 409

        # A separate lock-held probe makes the status endpoint unavailable.
        # The 503 must not imply that any prior task or vehicle has stopped.
        (tmp_path/'release').unlink()
        (tmp_path/'entered').unlink()
        probe_outcome = []
        def check():
            req = urllib.request.Request(url+'/api/v1/preflight', headers=headers,
                                         data=b'{"task":"map_room"}')
            with urllib.request.urlopen(req, timeout=10) as response:
                probe_outcome.append(response.status)
        probe = threading.Thread(target=check)
        probe.start()
        for _ in range(100):
            if (tmp_path/'entered').exists():
                break
            time.sleep(.05)
        assert (tmp_path/'entered').exists()
        request = urllib.request.Request(url+'/api/v1/requests/revoke',headers=headers,
                    data=b'{"request_id":"never-arrived"}')
        try:
            urllib.request.urlopen(request,timeout=2)
            assert False, 'a busy manager cannot confirm revocation'
        except urllib.error.HTTPError as exc:
            data=json.load(exc)
            assert exc.code==503 and data['task_outcome']=='unknown'
            assert data['stopped_verified'] is None
        try:
            urllib.request.urlopen(urllib.request.Request(url+'/api/v1/status', headers=headers), timeout=2)
            assert False, 'status must report an unknown result while the manager is busy'
        except urllib.error.HTTPError as exc:
            data = json.load(exc)
            assert exc.code == 503 and data['code'] == 'TASK_STATUS_BUSY'
            assert data['task_outcome'] == 'unknown'
            assert data['motion_submitted'] is None and data['stopped_verified'] is None
        (tmp_path/'release').touch()
        probe.join(5)
        assert not probe.is_alive() and probe_outcome == [200]

        # Only the explicit unscoped operator request reaches mode startup.
        request = urllib.request.Request(url+'/api/v1/preparation/cancel', headers=headers, data=b'{}')
        with urllib.request.urlopen(request, timeout=2) as response:
            result = json.load(response)
        assert result['runtime_preparation_cancel_requested'] is True
        assert (tmp_path/'runtime-cancelled').exists()

        request = urllib.request.Request(url+'/api/v1/service-diagnostics?secret=not-recorded', headers=headers)
        with urllib.request.urlopen(request, timeout=3) as response:
            data = json.load(response)
        serialized = json.dumps(data)
        assert token not in serialized and 'not-recorded' not in serialized
        status_rows = [row for row in data['requests'] if row['route']=='/api/v1/status']
        assert {row['status'] for row in status_rows} >= {200, 503}
        task_rows = [row for row in data['requests'] if row['route']=='/api/v1/tasks']
        assert task_rows and max(row['probe_s'] for row in task_rows) >= .7
    finally:
        (tmp_path/'release').touch()
        proc.terminate()
        proc.wait(timeout=12)
        proc.stderr.close()
