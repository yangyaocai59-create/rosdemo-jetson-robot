import sys,unittest,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fixed_home import home_pose,require_at_home
class FixedHome(unittest.TestCase):
 def setUp(self):self.config={'frame_id':'map','map_prefix':'/maps/room','map_sha256':'abc','pose':[0.,0.,0.]}
 def test_fixed_home_not_parking_or_target(self):
  c=dict(self.config,last_pose=[3,-5,.1],target=[4,-5,0])
  self.assertEqual(home_pose(c,'/maps/room','abc'),[0,0,0])
 def test_at_doorway_and_small_tolerance(self):require_at_home([.1,0,.1],[0,0,0])
 def test_refuse_bottle_location(self):
  with self.assertRaisesRegex(ValueError,'Return pose outside tolerance'):require_at_home([2.95,-5.54,.11],[0,0,0])
 def test_refuse_wrong_heading(self):
  with self.assertRaises(ValueError):require_at_home([0,0,math.pi],[0,0,0])
 def test_heading_wrap(self):require_at_home([0,0,-math.pi+.01],[0,0,math.pi-.01])
 def test_wrong_map_rejected(self):
  for prefix,sha in [('/maps/new','abc'),('/maps/room','changed')]:
   with self.assertRaises(ValueError):home_pose(self.config,prefix,sha)
 def test_invalid_home(self):
  with self.assertRaises(ValueError):home_pose(dict(self.config,pose=[float('nan'),0,0]),'/maps/room','abc')
 def test_no_mutation(self):
  home=home_pose(self.config,'/maps/room','abc');home[0]=9
  self.assertEqual(self.config['pose'],[0,0,0])
if __name__=='__main__':unittest.main()
