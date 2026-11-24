"""HTTP maintenance cancellation with an in-memory fake process; no robot stack."""
import json, os, socket, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

CHILD = r'''
import os,sys
from pathlib import Path
sys.path.insert(0,os.environ['TEST_TASK_DIR'])
import server
Original=server.Manager
class FakeProcess:
 def send_signal(self,sig):Path(os.environ['TEST_SIGNAL']).write_text(str(sig))
 def poll(self):return None
class FakeManager(Original):
 def __init__(self,*a,**k):
  super().__init__(*a,**k)
  self.current={'id':'test-current','task':'find_bottle','state':'running','cancel_requested':False}
  self.process=FakeProcess()
  self.recovery_error={'code':'TEST_STORAGE','message':'storage error'}
 def poll(self):return None
 def shutdown(self):pass
server.Manager=FakeManager
server.main()
'''


def test_storage_maintenance_allows_explicit_cancel(tmp_path):
    tasks=Path(__file__).resolve().parents[1]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env=dict(os.environ,TEST_TASK_DIR=str(tasks),TEST_SIGNAL=str(tmp_path/'signal'))
    proc=subprocess.Popen([sys.executable,'-c',CHILD,'--host','127.0.0.1','--port',str(port),
                           '--state-dir',str(tmp_path/'state')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    url=f'http://127.0.0.1:{port}'
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(url,timeout=.2):break
            except OSError:time.sleep(.05)
        token=(tmp_path/'state'/'access_token').read_text()
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
        request=urllib.request.Request(url+'/api/v1/cancel',headers=headers,data=b'{"task_id":"wrong-task"}')
        try:urllib.request.urlopen(request,timeout=2);assert False
        except urllib.error.HTTPError as exc:assert exc.code==409
        assert not (tmp_path/'signal').exists()
        request=urllib.request.Request(url+'/api/v1/cancel',headers=headers,data=b'{"task_id":"test-current"}')
        with urllib.request.urlopen(request,timeout=2) as response:result=json.load(response)
        assert (tmp_path/'signal').exists() and result['cancel_requested'] is True
        assert result['stopped_verified'] is None and result['record_persisted'] is False
        request=urllib.request.Request(url+'/api/v1/requests/revoke',headers=headers,data=b'{"request_id":"late-request-1"}')
        try:urllib.request.urlopen(request,timeout=2);assert False
        except urllib.error.HTTPError as exc:assert exc.code==409
    finally:
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()

BLOCKED_SPAWN_CHILD = r'''
import os,sys,time,json
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,os.environ['TEST_TASK_DIR'])
import server
# server.main replaces the injected manager preflight. Never invoke the real
# launcher or inspect ROS/hardware in this HTTP concurrency fixture.
def fake_run(command,**kwargs):
 if not isinstance(command,list) or 'preflight' not in command:raise AssertionError('unexpected subprocess invocation')
 return SimpleNamespace(returncode=0,stdout=json.dumps({'ready':True,'issues':[],'loaded_map':{'prefix':'/test/map','mode':'localization','sha256':'a'*64,'disk_bundle':{'source':'disk_artifact_snapshot','algorithm':'sha256_manifest_artifacts_v1','digest':'2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b','files':{e:{'sha256':'a'*64} for e in ('.yaml','.pgm','.posegraph','.data')}},'publisher_session':{'scope':'observed_dds_publisher_endpoints','expected':{'node':'/slam_toolbox','map_gid':'01'*24,'tf_gid':'02'*24},'invalidated':False,'error':None}}}))
server.subprocess=SimpleNamespace(run=fake_run,TimeoutExpired=server.subprocess.TimeoutExpired)
Original=server.Manager
class FakeProcess:
 pid=123456
 def send_signal(self,sig):Path(os.environ['TEST_SIGNAL']).write_text(str(sig))
 def poll(self):return None
class FakeManager(Original):
 def __init__(self,*a,**k):
  def spawn(*a,**k):
   Path(os.environ['TEST_ENTERED']).touch()
   deadline=time.monotonic()+8
   while not Path(os.environ['TEST_RELEASE']).exists() and time.monotonic()<deadline:time.sleep(.01)
   return FakeProcess()
  k.update(spawn=spawn,preflight=lambda _: {'ready':True})
  a=(a[0],Path(os.environ['TEST_PHOTOS']),*a[2:])
  super().__init__(*a,**k)
 def poll(self):pass
 def shutdown(self):pass
server.Manager=FakeManager
server.main()
'''


def test_revoke_http_signals_intent_before_locked_spawn_returns(tmp_path):
    import threading
    tasks=Path(__file__).resolve().parents[1]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env=dict(os.environ,TEST_TASK_DIR=str(tasks),TEST_SIGNAL=str(tmp_path/'signal'),
             TEST_ENTERED=str(tmp_path/'entered'),TEST_RELEASE=str(tmp_path/'release'),
             TEST_PHOTOS=str(tmp_path/'photos'))
    proc=subprocess.Popen([sys.executable,'-c',BLOCKED_SPAWN_CHILD,'--host','127.0.0.1','--port',str(port),
                           '--state-dir',str(tmp_path/'state')],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    url=f'http://127.0.0.1:{port}'
    thread=None
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(url,timeout=.2):break
            except OSError:time.sleep(.05)
        token=(tmp_path/'state'/'access_token').read_text()
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
        task={'task':'find_bottle','allow_motion':True,'request_id':'late-request-1'}
        response_codes=[]
        def submit():
            req=urllib.request.Request(url+'/api/v1/tasks',headers=headers,data=json.dumps(task).encode())
            try:
                with urllib.request.urlopen(req,timeout=10) as resp:response_codes.append(resp.status)
            except urllib.error.HTTPError as exc:response_codes.append(exc.code)
        thread=threading.Thread(target=submit);thread.start()
        for _ in range(100):
            if (tmp_path/'entered').exists():break
            time.sleep(.03)
        assert (tmp_path/'entered').exists()
        req=urllib.request.Request(url+'/api/v1/requests/revoke',headers=headers,data=b'{"request_id":"late-request-1"}')
        try:urllib.request.urlopen(req,timeout=2);assert False
        except urllib.error.HTTPError as exc:
            body=json.load(exc)
            assert exc.code==503 and body['task_outcome']=='unknown' and body['stopped_verified'] is None
        (tmp_path/'release').touch();thread.join(5)
        assert not thread.is_alive() and (tmp_path/'signal').exists()
        req=urllib.request.Request(url+'/api/v1/requests/revoke',headers=headers,data=b'{"request_id":"late-request-1"}')
        with urllib.request.urlopen(req,timeout=2) as resp:result=json.load(resp)
        assert result['accepted'] is True and result['revoked'] is False and result['stopped_verified'] is None
    finally:
        (tmp_path/'release').touch()
        if thread is not None:thread.join(3)
        proc.terminate();proc.wait(timeout=12);proc.stderr.close()
