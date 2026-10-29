import sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from preview_object_mission import astar,candidates
class MissionPreview(unittest.TestCase):
 def test_no_diagonal_through_corner(self):
  self.assertIsNone(astar(np.array([[1,0],[0,1]],dtype=bool),(0,0),(1,1)))
 def test_unknown_area_is_not_a_route(self):
  a=np.ones((12,12),dtype=bool);a[:,6]=False
  self.assertIsNone(astar(a,(3,3),(3,8)))
 def test_safe_candidates_face_target_and_preserve_standoff(self):
  free=np.ones((80,80),dtype=bool);out,reason=candidates(free,.05,(-2.,-2.),(0.,0.),(.8,0.))
  self.assertEqual(reason,'candidates_found');self.assertTrue(out)
  for c in out:
   self.assertGreaterEqual(c['standoff_m'],.79);self.assertGreaterEqual(c['static_clearance_m'],.45)
 def test_blocked_start_does_not_bypass_clearance(self):
  a=np.ones((80,80),dtype=bool);a[40,40]=False
  self.assertEqual(candidates(a,.05,(-2.,-2.),(0.,0.),(.8,0.))[1],'robot_pose_outside_known_free_clearance')
 def test_invalid_inputs_fail_closed(self):
  with self.assertRaises(ValueError):candidates(np.ones((80,80),bool),.05,(-2.,-2.),(0.,0.),(.8,0.),clearance=.2)
if __name__=='__main__':unittest.main()
