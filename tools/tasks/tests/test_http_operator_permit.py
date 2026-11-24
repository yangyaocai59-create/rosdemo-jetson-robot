"""Real localhost HTTP + production permit; only an inert temporary launcher.

The launcher cannot start robot software. Preflight is a fake response; runtime
mode endpoints are never called. No sensor, ROS node or motion is started.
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

CHILD = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0,os.environ['FIXTURE_TASKS'])
import server
root=Path(os.environ['FIXTURE_ROOT'])
original=server.Manager
class FixtureManager(original):
 def __init__(self,*args,**kwargs):
  args=list(args);args[1]=root/'photos';args[2]=root/'inert.sh'
  super().__init__(*args,**kwargs)
  assert self.preexec_gate is True
 def _event(self,code,message):
  if code=='task_prepared':
   assert self.preparation_gate.state=='pending'
   assert not (root/'marker').exists()
   (root/'entered').write_text('pending')
   deadline=time.monotonic()+8
   while not (root/'release').exists() and time.monotonic()<deadline:time.sleep(.01)
  return super()._event(code,message)
server.Manager=FixtureManager
run=server.subprocess.run
def readiness(command,*args,**kwargs):
 if isinstance(command,list) and 'preflight' in command:
  class Result:
   returncode=0
   stdout=json.dumps({'ready':True,'issues':[],'motion_submitted':False})
  return Result()
 return run(command,*args,**kwargs)
server.subprocess.run=readiness
server.main()
'''


def test_http_cancel_revokes_pending_operator_permit_before_exec(tmp_path):
    tasks=Path(__file__).resolve().parents[1]
    (tmp_path/'inert.sh').write_text('#!/bin/bash\nprintf done > "$FIXTURE_MARKER"\n')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env=dict(os.environ,FIXTURE_TASKS=str(tasks),FIXTURE_ROOT=str(tmp_path),
             FIXTURE_MARKER=str(tmp_path/'marker'))
    process=subprocess.Popen([sys.executable,'-c',CHILD,'--host','127.0.0.1',
                              '--port',str(port),'--state-dir',str(tmp_path/'state')],
                             env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    url='http://127.0.0.1:'+str(port);worker=None;outcome=[]
    try:
        deadline=time.monotonic()+6
        while True:
            try:
                with urllib.request.urlopen(url,timeout=.2):break
            except OSError:
                if process.poll() is not None or time.monotonic()>=deadline:
                    raise AssertionError('temporary HTTP service did not start')
                time.sleep(.03)
        token=(tmp_path/'state'/'access_token').read_text().strip()
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
        def request(path,body=None):
            req=urllib.request.Request(url+'/api/v1/'+path,headers=headers,
                data=None if body is None else json.dumps(body).encode())
            with urllib.request.urlopen(req,timeout=3) as response:return json.load(response)
        def submit():
            try:outcome.append(request('tasks',{'task':'map_room','allow_motion':True,
                      'new_map_confirmed':True,'request_id':'http-operator-permit-1'}))
            except urllib.error.HTTPError as exc:outcome.append(exc.code)
            except Exception as exc:outcome.append(type(exc).__name__)
        worker=threading.Thread(target=submit);worker.start()
        deadline=time.monotonic()+5
        while not (tmp_path/'entered').exists() and time.monotonic()<deadline:time.sleep(.02)
        assert (tmp_path/'entered').exists() and not (tmp_path/'marker').exists()
        receipt=request('preparation/cancel',{'request_id':'http-operator-permit-1'})
        assert receipt['task_preparation_cancel_requested'] is True
        assert not (tmp_path/'marker').exists()
        (tmp_path/'release').write_text('release')
        worker.join(4)
        assert not worker.is_alive() and outcome==[409]
        status=request('status')
        assert status['current']['launch_state']=='permit_not_granted'
        # The background poll may already have observed the inert child's
        # exit. Process completion must still not become a physical stop proof.
        assert status['current']['state'] in ('cancelling','finished')
        assert status['motion_ownership']['state']=='reserved'
        assert (status['current'].get('result') or {}).get('stopped_verified') is not True
        assert not (tmp_path/'marker').exists()
    finally:
        (tmp_path/'release').write_text('release')
        if worker:worker.join(4)
        process.terminate()
        try:process.wait(timeout=12)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
        process.stderr.close()
