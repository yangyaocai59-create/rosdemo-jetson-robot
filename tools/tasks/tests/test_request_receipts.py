"""Pending validation: pure fake-process tests, no ROS or real task launch."""
import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager
class Receipts(unittest.TestCase):
 def test_query_never_submits_or_replays(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);calls=[]
   m=Manager(root/'state',root/'photos','launcher',lambda *a,**kw:calls.append(a) or SimpleNamespace(poll=lambda:None))
   self.assertFalse(m.request_status('request-one')['accepted']);self.assertEqual(calls,[])
   try:
    result=m.start(dict(task='find_object',target='bottle',allow_motion=True,request_id='request-one'))
    for _ in range(3):
     status=m.request_status('request-one');self.assertTrue(status['accepted']);self.assertEqual(status['task_id'],result['id']);self.assertFalse(status['motion_submitted'])
    self.assertEqual(len(calls),1)
   finally:
    if m.log:m.log.close()
 def test_truncated_log_preserves_good_events(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);state=root/'state';state.mkdir()
   row={'sequence':8,'text':'saved','unix_s':1,'task_id':'old'}
   (state/'events.jsonl').write_text(json.dumps(row)+'\n{unfinished')
   m=Manager(state,root/'photos','launcher',lambda *a,**kw:self.fail('must not launch'))
   self.assertEqual(m.sequence,8);self.assertEqual(m.event_list(0),[row]);self.assertIsNone(m.current)
if __name__=='__main__':unittest.main()
