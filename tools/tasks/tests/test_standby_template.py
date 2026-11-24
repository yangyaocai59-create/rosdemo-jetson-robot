import configparser
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import startup_message


def test_service_startup_does_not_log_token():
 token='secret-example-123'
 assert token not in startup_message(8083,token,True)
 assert token in startup_message(8083,token,False)


def test_optional_template_only_starts_redacted_web_service():
 root=Path(__file__).resolve().parents[3]
 unit=configparser.ConfigParser(interpolation=None);unit.read(root/'deploy/systemd/rosdemo-task-standby.service')
 assert unit['Service']['ExecStart'].endswith('runtime.sh serve --redact-startup-token')
 assert unit['Service']['Restart']=='no'
 assert unit['Service']['KillMode']=='process' and unit['Service']['SendSIGKILL']=='no'
 assert 'ExecStartPre' not in unit['Service'] and 'ExecStartPost' not in unit['Service']


def test_redacted_service_process_starts_without_logging_access_token(tmp_path):
 script=Path(__file__).resolve().parents[1]/'server.py'
 proc=subprocess.Popen([sys.executable,str(script),'--host','127.0.0.1','--port','0',
                        '--state-dir',str(tmp_path),'--redact-startup-token'],
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 try:
  end=time.monotonic()+5
  while time.monotonic()<end and not (tmp_path/'access_token').is_file():
   assert proc.poll() is None
   time.sleep(.02)
  token=(tmp_path/'access_token').read_text().strip()
  # Let server finish creating its local HTTP listener; it launches no devices.
  time.sleep(.15)
 finally:
  proc.terminate()
  out,err=proc.communicate(timeout=12)
 assert proc.returncode==0 and token not in out+err
 assert 'runtime.sh url' in out
 assert not (tmp_path/'manager.json').exists()
