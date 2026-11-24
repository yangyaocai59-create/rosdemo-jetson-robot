"""Authenticated cancellation precedes simulated stuck writer metadata I/O.

Only fake process objects and temporary files/localhost HTTP are used. No
launcher, sensor, ROS node or real signal to a robot process is involved.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

CHILD=r'''
import os,sys,time
from pathlib import Path
sys.path.insert(0,os.environ['FIXTURE_TASKS'])
import server
root=Path(os.environ['FIXTURE_ROOT'])
Lease=server.StateWriterLease
class BlockedLease(Lease):
 def verify(self):
  if (root/'block').exists():
   (root/'writer-waiting').write_text('waiting')
   until=time.monotonic()+8
   while not (root/'release').exists() and time.monotonic()<until:time.sleep(.01)
  return super().verify()
server.StateWriterLease=BlockedLease
Manager=server.Manager
class Process:
 def send_signal(self,sig):(root/'signal').write_text(str(sig))
 def poll(self):return None
class FakeManager(Manager):
 def __init__(self,*args,**kwargs):
  args=list(args);args[1]=root/'photos'
  super().__init__(*args,**kwargs)
  self.current={'id':'known-task','task':'find_bottle','state':'searching','cancel_requested':False}
  self.process=Process()
  self.active_bound_submission={'task_id':'known-task','request_id':'known-request',
    'owner_digest':None,'process':self.process,'cancelled':False,'signal':None,'reported':False}
  self.closing=os.environ['FIXTURE_CLOSING']=='true'
 def poll(self):return None
 def shutdown(self):pass
server.Manager=FakeManager
server.main()
'''


@pytest.mark.parametrize('closing',[False,True])
def test_cancel_signals_before_writer_verification_and_during_closing(tmp_path,closing):
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    tasks=Path(__file__).resolve().parents[1]
    env=dict(os.environ,FIXTURE_TASKS=str(tasks),FIXTURE_ROOT=str(tmp_path),
             FIXTURE_CLOSING='true' if closing else 'false')
    proc=subprocess.Popen([sys.executable,'-c',CHILD,'--host','127.0.0.1','--port',str(port),
                           '--state-dir',str(tmp_path/'state')],env=env,
                          stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    url='http://127.0.0.1:'+str(port);worker=None;outcomes=[]
    try:
        until=time.monotonic()+6
        while True:
            try:
                with urllib.request.urlopen(url,timeout=.2):break
            except OSError:
                if proc.poll() is not None or time.monotonic()>=until:raise AssertionError('HTTP fixture not ready')
                time.sleep(.03)
        token=(tmp_path/'state'/'access_token').read_text().strip()
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
        # Invalid task must never signal even with the shared operator token.
        req=urllib.request.Request(url+'/api/v1/cancel',headers=headers,data=b'{"task_id":"wrong-task"}')
        with pytest.raises(urllib.error.HTTPError) as error:urllib.request.urlopen(req,timeout=2)
        assert error.value.code==409 and not (tmp_path/'signal').exists()
        (tmp_path/'block').write_text('block writer')
        def cancel():
            try:
                request=urllib.request.Request(url+'/api/v1/cancel',headers=headers,data=b'{"task_id":"known-task"}')
                with urllib.request.urlopen(request,timeout=5) as response:outcomes.append(json.load(response))
            except Exception as exc:outcomes.append(type(exc).__name__)
        worker=threading.Thread(target=cancel);worker.start()
        until=time.monotonic()+3
        while not (tmp_path/'signal').exists() and time.monotonic()<until:time.sleep(.01)
        assert (tmp_path/'signal').exists(),'writer metadata blocked signal delivery'
        assert worker.is_alive(),'response should await conservative state reconciliation'
        (tmp_path/'release').write_text('release')
        worker.join(4)
        assert not worker.is_alive() and len(outcomes)==1 and isinstance(outcomes[0],dict)
        assert outcomes[0]['cancel_requested'] is True
        assert (outcomes[0].get('result') or {}).get('stopped_verified') is not True
    finally:
        (tmp_path/'release').write_text('release')
        if worker:worker.join(4)
        proc.terminate()
        try:proc.wait(timeout=12)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
        proc.stderr.close()
