import json
import signal
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.errors import TaskError
from skills.capture_process import CaptureProcessProvider


class Child:
 def __init__(self,code=None,ignore=False):self.returncode=code;self.ignore=ignore;self.terminated=False;self.killed=False;self.pid=987654
 def poll(self):return self.returncode
 def terminate(self):
  self.terminated=True
  if not self.ignore:self.returncode=-15
 def kill(self):
  self.killed=True
  if not self.ignore:self.returncode=-9
 def wait(self,timeout):
  if self.returncode is None:raise subprocess.TimeoutExpired('fake',timeout)
  return self.returncode

def fake_signal(child):
 def send(pid,sig):
  assert pid==child.pid
  if sig==0:
   if child.poll() is not None:raise ProcessLookupError()
  elif sig==signal.SIGTERM:child.terminate()
  elif sig==signal.SIGKILL:child.kill()
 return send


def test_owned_capture_uses_fixed_command_and_returns_declared_path(tmp_path):
 child=Child(0);calls=[]
 def spawn(command,**kw):
  calls.append((command,kw));kw['stdout'].write(json.dumps({'saved':str(tmp_path/'photos'/'a')}));return child
 provider=CaptureProcessProvider('bottle',tmp_path/'photos',tmp_path/'logs',spawn=spawn,signal_group=fake_signal(child))
 assert provider('view-1',threading.Event())==tmp_path/'photos'/'a'
 cmd,options=calls[0]
 assert cmd[0]=='bash' and cmd[1].endswith('/capture_object.sh')
 assert '--require-map-position' in cmd and '--require-search-target' in cmd
 assert options['start_new_session'] is True and options['env']['ROS_DOMAIN_ID']=='0'


def test_cancel_terminates_only_owned_child_and_returns_no_photo(tmp_path):
 child=Child();cancel=threading.Event()
 def spawn(*_,**__):cancel.set();return child
 provider=CaptureProcessProvider('bottle',tmp_path/'photos',tmp_path/'logs',spawn=spawn,signal_group=fake_signal(child))
 assert provider('view-1',cancel) is None
 assert child.terminated and not child.killed


def test_unresponsive_capture_is_not_reported_as_stopped(tmp_path):
 child=Child(ignore=True);cancel=threading.Event()
 def spawn(*_,**__):cancel.set();return child
 provider=CaptureProcessProvider('bottle',tmp_path/'photos',tmp_path/'logs',spawn=spawn,signal_group=fake_signal(child))
 with pytest.raises(TaskError) as exc:provider('view-1',cancel)
 assert exc.value.detail['reason']=='CAPTURE_TERMINATION_UNCONFIRMED'
 assert child.terminated and child.killed


def test_timeout_is_failure_and_requests_child_exit(tmp_path):
 child=Child();ticks=iter([0.,100.])
 provider=CaptureProcessProvider('bottle',tmp_path/'photos',tmp_path/'logs',spawn=lambda *a,**k:child,
                                 clock=lambda:next(ticks),sleep=lambda _:None,signal_group=fake_signal(child))
 with pytest.raises(TaskError) as exc:provider('view-1',threading.Event())
 assert exc.value.detail['reason']=='CAPTURE_TIMEOUT' and child.terminated


def test_unsupported_target_or_unbounded_time_refused(tmp_path):
 with pytest.raises(ValueError):CaptureProcessProvider('unsupported',tmp_path,tmp_path)
 with pytest.raises(ValueError):CaptureProcessProvider('bottle',tmp_path,tmp_path,process_timeout_s=300)


def test_real_owned_stub_process_is_cancelled_without_ros_or_camera(tmp_path):
 marker=tmp_path/'started';script=tmp_path/'read_only_stub.sh'
 script.write_text('printf ready > '+shlex.quote(str(marker))+'\nexec /usr/bin/python3 -c '+shlex.quote('import time; time.sleep(60)')+'\n')
 provider=CaptureProcessProvider('bottle',tmp_path/'photos',tmp_path/'logs')
 provider.script=script
 cancel=threading.Event();values=[];errors=[]
 def run():
  try:values.append(provider('view-a',cancel))
  except Exception as exc:errors.append(exc)
 worker=threading.Thread(target=run,daemon=True);worker.start()
 end=time.monotonic()+3
 while not marker.exists() and time.monotonic()<end:time.sleep(.01)
 assert marker.exists()
 cancel.set();worker.join(3)
 assert not worker.is_alive() and not errors and values==[None]
