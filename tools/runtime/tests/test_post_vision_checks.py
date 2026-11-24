import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from runtime.post_vision_checks import assess

class PostVisionChecks(unittest.TestCase):
 def test_gaps_and_bad_state_are_not_accepted(self):
  rows={'scan':[(i/10,True) for i in range(31)],'odom':[(i/10,True) for i in range(31)],
        'state':[(0,True),(1,True),(2,True),(3,True)],'tf':[(i/5,True) for i in range(16)]}
  self.assertEqual(assess(rows,0,3)[0],[])
  rows['scan']=[(0,True),(2.9,True),(3,True)]
  rows['state'][1]=(1,False)
  issues,_=assess(rows,0,3)
  self.assertIn('雷达连续性或时间戳异常',issues)
  self.assertIn('监督器未持续保持暂停和就绪',issues)
 def test_incomplete_window_and_stale_tf_fail(self):
  issues,_=assess({'tf':[(0,True),(1,False)]},0,3)
  self.assertEqual(len(issues),4)
