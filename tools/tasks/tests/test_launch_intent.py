"""Crash-window simulation using fake processes only; no hardware commands."""
import json,signal,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager,Conflict,PreparationPending

class SimulatedPowerLoss(BaseException):pass

class LaunchIntent(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name);self.payload={'task':'find_bottle','allow_motion':True,'request_id':'intent-test-request'}
 def manager(self,spawn):
  m=Manager(self.root/'state',self.root/'photos','unused-launcher',spawn)
  self.addCleanup(lambda:m.log.close() if m.log else None)
  return m
 def test_intent_exists_before_spawn_and_restart_never_replays(self):
  calls=[]
  def spawn(*args,**kwargs):
   saved=json.loads((self.root/'state/manager.json').read_text())
   self.assertEqual(saved['current']['launch_state'],'intent_saved_before_spawn')
   self.assertEqual(saved['requests'][self.payload['request_id']],saved['current']['id'])
   calls.append(1);raise SimulatedPowerLoss()
  m=self.manager(spawn)
  with self.assertRaises(SimulatedPowerLoss):m.start(self.payload)
  # An actual process death releases its open flock; raising in the same
  # Python process does not, so model that kernel cleanup explicitly.
  m.motion_ownership.close_without_release()
  restored=self.manager(lambda *a,**kw:self.fail('restart must not spawn'))
  self.assertEqual(restored.current['state'],'interrupted')
  self.assertTrue(restored.request_status(self.payload['request_id'])['accepted'])
  self.assertTrue(restored.start(self.payload)['duplicate'])
  with self.assertRaises(Conflict):restored.start(dict(self.payload,request_id='new-intent-request'))
  self.assertEqual(len(calls),1)
 def test_intent_disk_failure_prevents_spawn(self):
  m=self.manager(lambda *a,**kw:self.fail('must not spawn without durable intent'))
  with patch.object(m,'_save',side_effect=OSError('disk unavailable')):
   with self.assertRaises(OSError):m.start(self.payload)
  self.assertIsNone(m.process);self.assertEqual(m.current['state'],'interrupted')
  self.assertEqual(m.current['interruption_reason'],'launch_intent_write_failed')
 def test_failure_after_spawn_keeps_request_and_process_owned(self):
  class Process:
   def __init__(self):self.signals=[]
   def poll(self):return None
   def send_signal(self,value):self.signals.append(value)
  m=self.manager(lambda *a,**kw:Process());original=m._save;calls=[]
  def save():
   calls.append(1)
   if len(calls)>1:raise OSError('failed after spawn')
   original()
  with patch.object(m,'_save',side_effect=save):
   with self.assertRaises(OSError):m.start(self.payload)
  self.assertIsNotNone(m.process)
  self.assertEqual(m.process.signals,[signal.SIGINT])
  self.assertEqual(m.current['state'],'cancelling')
  restored=self.manager(lambda *a,**kw:self.fail('must not spawn'))
  self.assertEqual(restored.current['state'],'interrupted')
  self.assertEqual(restored.recovery_error['code'],'TASK_OWNER_UNVERIFIED')
  with self.assertRaises(PreparationPending):restored.request_status(self.payload['request_id'])

if __name__=='__main__':unittest.main()
