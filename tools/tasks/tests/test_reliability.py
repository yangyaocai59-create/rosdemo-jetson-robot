import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager,Conflict
from search_result import describe
class Reliability(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.calls=[]
  class P:
   def poll(self):return None
  self.m=Manager(self.root/'state',self.root/'photos','entry',lambda *a,**kw:self.calls.append((a,kw)) or P())
  self.addCleanup(lambda:self.m.log.close() if self.m.log else None)
 def payload(self,task='find_bottle'):
  return dict(task=task,allow_motion=True,request_id='test-request',parent_task_id='prior',recovery_confirmed=True)
 def previous(self):
  directory=self.root/'photos/prior';directory.mkdir()
  result=dict(stopped_verified=True,returned=False,home=[0,0,0],map_prefix='/map',map_sha256='hash',error='failure')
  (directory/'result.json').write_text(json.dumps(result))
  self.m.current=dict(id='prior',task='find_bottle',state='finished',directory=str(directory),result=result)
 def test_preflight_blocks_without_spawn(self):
  self.m.preflight=lambda task:dict(ready=False,issues=['Base fault: HEALTH_MANAGER'])
  with self.assertRaisesRegex(Conflict,'HEALTH_MANAGER'):self.m.start(self.payload())
  self.assertFalse(self.calls)
 def test_recovery_requires_matching_parent(self):
  self.previous();p=self.payload('resume_search');p['parent_task_id']='other'
  with self.assertRaises(ValueError):self.m.start(p)
  self.assertFalse(self.calls)
 def test_return_uses_original_home_and_archives(self):
  self.previous();self.m.start(self.payload('return_home'))
  env=self.calls[0][1]['env'];self.assertEqual(env['ROSDEMO_SEARCH_OPERATION'],'return_home')
  self.assertEqual(json.loads(Path(env['ROSDEMO_RECOVERY_RESULT']).read_text())['home'],[0,0,0]);self.assertEqual(len(self.m.history()),1)
 def test_returned_task_cannot_recover(self):
  self.previous();self.m.current['result']['returned']=True
  with self.assertRaises(Conflict):self.m.start(self.payload('return_home'))
 def test_unknown_return_cannot_recover(self):
  self.previous()
  for value in (None,'false','true',0,1):
   self.m.current['result']['returned']=value
   for task in ('return_home','resume_search'):
    with self.assertRaises(Conflict):self.m.start(self.payload(task))
  del self.m.current['result']['returned']
  for task in ('return_home','resume_search'):
   with self.assertRaises(Conflict):self.m.start(self.payload(task))
  self.assertFalse(self.calls)
 def test_explicit_failed_return_can_resume(self):
  self.previous();self.m.start(self.payload('resume_search'))
  self.assertEqual(self.calls[0][1]['env']['ROSDEMO_SEARCH_OPERATION'],'resume_search')
 def test_photo_warning_not_success(self):
  r=dict(error=None,stopped_verified=True,returned=True,capture_warning='timeout')
  self.assertEqual(describe(r)['code'],'capture_unconfirmed_returned')
  r['error']='Base fault';self.assertEqual(describe(r)['code'],'failed')
 def test_restart_restores_events(self):
  self.m._event('test','test');other=Manager(self.root/'state',self.root/'photos','entry')
  self.assertEqual(other.event_list(0)[0]['text'],'test')
