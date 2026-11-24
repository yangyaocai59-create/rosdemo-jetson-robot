"""Owned, cancellable adapter for the existing read-only capture executable.

Not wired to production. No arbitrary command, motion publisher, ROS client or
automatic retry. The parent still owns navigation cancellation and stop proof.
"""
import json
import os
import signal
import subprocess
import time
import uuid
from pathlib import Path

from framework.errors import capture_error
from framework.policy import target_name


class CaptureProcessProvider:
 def __init__(self,target,output_root,log_dir,*,domain_id=0,localhost_only=False,
              capture_timeout_s=8.,process_timeout_s=18.,spawn=subprocess.Popen,
              clock=time.monotonic,sleep=time.sleep,signal_group=os.killpg):
  target_name(target)
  if type(domain_id) is not int or not 0<=domain_id<=232:raise ValueError('invalid ROS domain')
  if type(localhost_only) is not bool:raise ValueError('invalid ROS locality')
  if type(capture_timeout_s) not in (int,float) or not 3<=capture_timeout_s<=12:raise ValueError('invalid capture timeout')
  if type(process_timeout_s) not in (int,float) or not capture_timeout_s<=process_timeout_s<=30:raise ValueError('invalid process timeout')
  self.target=target;self.root=Path(output_root);self.logs=Path(log_dir)
  self.domain_id=domain_id;self.localhost_only=localhost_only
  self.capture_timeout_s=capture_timeout_s;self.process_timeout_s=process_timeout_s
  self.spawn=spawn;self.clock=clock;self.sleep=sleep;self.signal_group=signal_group
  self.script=Path(__file__).resolve().parents[1]/'camera/capture_object.sh'

 def _stop_child(self,child):
  if child is None:return
  def group_alive():
   try:self.signal_group(child.pid,0);return True
   except ProcessLookupError:return False
   except OSError as exc:raise capture_error('CAPTURE_TERMINATION_UNCONFIRMED','Capture process group cannot be inspected') from exc
  # If the parent already exited, never signal a potentially reused PID.
  if child.poll() is not None:
   if group_alive():raise capture_error('CAPTURE_TERMINATION_UNCONFIRMED','Capture process group still exists')
   return
  try:self.signal_group(child.pid,signal.SIGTERM)
  except ProcessLookupError:pass
  except OSError as exc:raise capture_error('CAPTURE_TERMINATION_UNCONFIRMED','Cannot stop capture group') from exc
  try:child.wait(timeout=3)
  except subprocess.TimeoutExpired:
   try:self.signal_group(child.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   except OSError as exc:raise capture_error('CAPTURE_TERMINATION_UNCONFIRMED','Cannot stop capture group') from exc
   try:child.wait(timeout=2)
   except subprocess.TimeoutExpired as exc:raise capture_error('CAPTURE_TERMINATION_UNCONFIRMED','Owned capture process did not exit') from exc
  if child.poll() is None or group_alive():raise capture_error('CAPTURE_TERMINATION_UNCONFIRMED','Capture process group did not exit')

 def __call__(self,observation_id,cancel):
  if not isinstance(observation_id,str) or not observation_id:raise ValueError('observation ID required')
  if cancel.is_set():return None
  self.logs.mkdir(parents=True,exist_ok=True);self.root.mkdir(parents=True,exist_ok=True)
  nonce=uuid.uuid4().hex;stdout_path=self.logs/('capture_'+nonce+'.json');stderr_path=self.logs/('capture_'+nonce+'.log')
  command=['bash',str(self.script),'--target',self.target,'--require-map-position','--require-search-target',
           '--timeout',str(self.capture_timeout_s),'--output-root',str(self.root)]
  env=dict(os.environ,ROS_DOMAIN_ID=str(self.domain_id),ROS_LOCALHOST_ONLY='1' if self.localhost_only else '0')
  child=None;cleanup_attempted=False
  with stdout_path.open('x') as out,stderr_path.open('x') as err:
   try:
    if cancel.is_set():return None
    child=self.spawn(command,stdout=out,stderr=err,stdin=subprocess.DEVNULL,env=env,start_new_session=True)
    end=self.clock()+self.process_timeout_s
    while child.poll() is None:
     if cancel.is_set():
      cleanup_attempted=True;self._stop_child(child);return None
     if self.clock()>=end:
      cleanup_attempted=True;self._stop_child(child);raise capture_error('CAPTURE_TIMEOUT','Capture process timed out')
     self.sleep(.05)
    if cancel.is_set():return None
    if child.returncode!=0:raise capture_error('CAPTURE_PROCESS_FAILED','Capture process failed; see owned log')
   finally:
    if not cleanup_attempted:self._stop_child(child)
  if stdout_path.stat().st_size>65536:raise capture_error('CAPTURE_OUTPUT_INVALID','Capture output too large')
  try:value=json.loads(stdout_path.read_text());saved=value['saved']
  except (OSError,ValueError,TypeError,KeyError) as exc:raise capture_error('CAPTURE_OUTPUT_INVALID','Capture output invalid') from exc
  if not isinstance(saved,str) or not saved:raise capture_error('CAPTURE_OUTPUT_INVALID','Capture path missing')
  return Path(saved)
