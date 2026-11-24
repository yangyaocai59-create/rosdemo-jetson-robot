"""Written only; no executor, ROS node or motion is started."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.executor_status import progress,inspect_status

class Progress(unittest.TestCase):
 def test_bound_progress_is_not_stop_evidence(self):
  value=progress('finished','done','test','task-a',100)
  result=inspect_status(value,'task-a',101)
  self.assertTrue(result['valid']);self.assertFalse(result['progress_is_stop_proof'])
  self.assertFalse(value['stop_verified'])
  self.assertEqual(inspect_status(value,'task-b',101)['reason'],'task_identity_mismatch')
 def test_legacy_progress_remains_explicitly_unbound(self):
  result=inspect_status({'state':'searching','message':'search','updated_unix_s':100},'a',100)
  self.assertTrue(result['valid']);self.assertEqual(result['identity'],'legacy_unbound')
 def test_age_and_format(self):
  value=progress('searching','search','test','a',100)
  self.assertEqual(inspect_status(value,'a',116)['reason'],'stale')
  self.assertEqual(inspect_status(value,'a',97)['reason'],'future_timestamp')
  for stamp in (True,float('nan'),'100'):
   value['updated_unix_s']=stamp
   self.assertFalse(inspect_status(value,'a',100)['valid'])
  self.assertFalse(inspect_status([],'a',100)['valid'])

if __name__=='__main__':unittest.main()
