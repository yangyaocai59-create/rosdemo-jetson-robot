import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager,Conflict
class Tasks(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.calls=[]
  class P:
   def poll(self):return None
  self.manager=Manager(self.root/'state',self.root/'photos','launcher',lambda *a,**kw:self.calls.append((a,kw)) or P())
  self.addCleanup(lambda:self.manager.log.close() if self.manager.log else None)
 def test_generic_target_is_argument_not_shell(self):
  self.manager.start({'task':'find_object','target':'apple','allow_motion':True,'request_id':'request-apple'})
  self.assertEqual(self.calls[0][1]['env']['ROSDEMO_SEARCH_TARGET'],'apple');self.assertEqual(self.manager.current['target'],'apple')
  self.assertEqual(len(list((self.root/'state/requests').glob('*.json'))),1)
 def test_unknown_and_mismatched_legacy_target_rejected(self):
  for task,target in [('find_object','person'),('find_bottle','apple'),('find_object','bottle; reboot')]:
   with self.assertRaises(ValueError):self.manager.start({'task':task,'target':target,'allow_motion':True,'request_id':'request-apple'})
  self.assertFalse(self.calls)
 def test_idempotency_cannot_change_target(self):
  p={'task':'find_object','target':'apple','allow_motion':True,'request_id':'request-apple'}
  self.manager.start(p);p['target']='cup'
  with self.assertRaises(Conflict):self.manager.start(p)
  self.assertEqual(len(self.calls),1)
