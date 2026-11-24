import sys,unittest,tempfile,json,time
from pathlib import Path
from types import SimpleNamespace as S
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mapping_adapter import outcome,mapping_status,mapping_error,mapping_cleanup_errors
from task_manager import Manager,Conflict
class Mapping(unittest.TestCase):
 def test_handoff_must_be_explicitly_verified_even_if_wheels_stopped(self):
  self.assertTrue(mapping_cleanup_errors({'stopped_verified':True}))
  self.assertTrue(mapping_cleanup_errors({'stopped_verified':True,'handoff_verified':False}))
  self.assertEqual(mapping_cleanup_errors({'stopped_verified':True,'handoff_verified':True}),[])
 def test_mapper_fault_is_preserved(self):
  from framework.contracts import classify
  error=mapping_error({'state':'FAULT','reason':'Base fault: HEALTH_MANAGER','saved':True,'stopped_verified':True})
  self.assertEqual(classify(error,stopped=True)['code'],'BASE_FAULT')
  self.assertEqual(mapping_error({'return_state':'FAILED','return_reason':'timeout'}),'timeout')
  self.assertIsNone(mapping_error({'state':'PARTIAL','reason':'unreachable_or_persistently_blocked','return_state':'SUCCEEDED'}))
  self.assertEqual(mapping_error({'state':'FAULT','reason':'base'},'cleanup failed'),'cleanup failed')
 def test_success_requires_all_evidence(self):
  r=dict(stopped_verified=True,saved=True,returned=True,mapping_complete=True)
  self.assertEqual(outcome(r)['code'],'success')
  self.assertEqual(outcome(dict(r,cleanup_errors=[{'step':'mapping_handoff'}]))['code'],'handoff_unconfirmed')
  for field,code in [('saved','save_failed'),('returned','return_failed'),('stopped_verified','stop_unverified'),('mapping_complete','partial')]:
   self.assertEqual(outcome(dict(r,**{field:False}))['code'],code)
 def test_cancel_not_return(self):self.assertEqual(outcome(dict(stopped_verified=True,saved=True,cancelled=True))['code'],'interrupted')
 def test_return_not_mapping(self):self.assertEqual(mapping_status({'state':'NAVIGATING','return_state':'IN_PROGRESS'})[0],'returning')
 def test_map_dispatch_and_no_retry(self):
  with tempfile.TemporaryDirectory() as tmp:
   calls=[];proc=S(poll=lambda:None)
   def spawn(cmd,**kw):calls.append(cmd);return proc
   m=Manager(Path(tmp)/'state',Path(tmp)/'photos',Path(tmp)/'object_search.sh',spawn)
   try:
    payload={'task':'map_room','allow_motion':True,'request_id':'mapping-123'}
    with self.assertRaises(ValueError):m.start(payload)
    payload['new_map_confirmed']=True
    a=m.start(payload);self.assertIn('mapping-adapter',calls[0]);self.assertIn('room',calls[0]);self.assertEqual(m.start(payload)['id'],a['id']);self.assertEqual(len(calls),1)
    with self.assertRaises(Conflict):m.start(dict(payload,request_id='mapping-456'))
    m.last_progress=time.monotonic()-61;m.poll();self.assertEqual(m.events[-1]['code'],'progress');count=len(m.events);m.poll();self.assertEqual(len(m.events),count)
   finally:
    if m.log:m.log.close()
if __name__=='__main__':unittest.main()


def test_legacy_mapping_rejects_managed_executor_before_any_spawn(monkeypatch):
    import mapping_adapter
    import pytest
    monkeypatch.setenv('ROSDEMO_EXECUTOR_HEALTH_FD','10')
    monkeypatch.setattr(mapping_adapter.subprocess,'Popen',lambda *a,**kw:pytest.fail('must not launch legacy stack'))
    with pytest.raises(RuntimeError,match='task-only executor'):
        mapping_adapter.main()
