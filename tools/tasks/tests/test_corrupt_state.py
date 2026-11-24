import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager,Conflict

class CorruptState(unittest.TestCase):
 def test_preserves_bad_state_and_blocks_new_task(self):
  for data in ('{truncated','[]','{"current":{},"sequence":1}', '{"current":null,"requests":[]}'):
   with self.subTest(data=data),tempfile.TemporaryDirectory() as d:
    root=Path(d);p=root/'manager.json';p.write_text(data)
    m=Manager(root,root/'photos','unused',lambda *a,**kw:self.fail('must not spawn'))
    self.assertTrue(m.status()['maintenance_required'])
    with self.assertRaises(Conflict):m.start({'task':'find_bottle','allow_motion':True,'request_id':'corrupt-state-test'})
    m.shutdown();self.assertEqual(p.read_text(),data)
 def test_missing_state_is_clean_first_start(self):
  with tempfile.TemporaryDirectory() as d:
   m=Manager(Path(d),Path(d)/'photos','unused')
   self.assertFalse(m.status()['maintenance_required']);self.assertIsNone(m.current)

if __name__=='__main__':unittest.main()
