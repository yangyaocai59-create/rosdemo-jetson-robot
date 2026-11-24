import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from observation_decision import empty_view_sufficient
from framework.policy import POLICY

class EmptyView(unittest.TestCase):
 def frames(self):
  return [{'status':'ok','stamp_ns':100_000_000_000+i*125_000_000,'objects':[]} for i in range(25)]
 def check(self,rows,now=103_000_000_000):return empty_view_sufficient(rows,now,'bottle',POLICY['search'])
 def test_continuous_empty_view_can_finish(self):self.assertTrue(self.check(self.frames()))
 def test_any_candidate_even_without_depth_keeps_recheck(self):
  rows=self.frames();rows[3]['objects']=[{'label':'bottle','confidence':.01,'depth_z_m':None,'box_xyxy':[10,10,30,30]}]
  self.assertFalse(self.check(rows))
  rows[3]['objects']=[{'label':'bottle'}]
  self.assertFalse(self.check(rows))
 def test_insufficient_stale_duplicate_or_invalid_never_finishes_early(self):
  rows=self.frames()
  for bad,now in ((rows[:10],103_000_000_000),(rows,104_000_000_000),
                  (rows+[rows[-1]],103_000_000_000),
                  (rows[:5]+rows[10:],103_000_000_000),
                  (rows+[{'status':'stale'}],103_000_000_000)):
   with self.subTest(bad=bad[-1]):self.assertFalse(self.check(bad,now))

if __name__=='__main__':unittest.main()
