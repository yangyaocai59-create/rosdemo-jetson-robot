import unittest,sys,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fixed_home import require_in_doorway,require_at_home
class DoorwayRegion(unittest.TestCase):
 def test_current_parking_allowed(self):require_in_doorway([.435,-.016,-.04],[0,0,0],.6)
 def test_heading_not_departure_constraint(self):require_in_doorway([.2,.1,math.pi],[0,0,0],.6)
 def test_bottle_location_refused(self):
  with self.assertRaises(ValueError):require_in_doorway([2.95,-5.54,.1],[0,0,0],.6)
 def test_radius_boundary(self):
  require_in_doorway([.6,0,0],[0,0,0],.6)
  with self.assertRaises(ValueError):require_in_doorway([.601,0,0],[0,0,0],.6)
 def test_return_still_precise_to_actual_departure(self):
  home=[.435,-.016,-.04];require_at_home(home,home)
  with self.assertRaises(ValueError):require_at_home([0,0,0],home)
 def test_invalid_radius(self):
  for r in (0,2,float('nan'),True):
   with self.assertRaises(ValueError):require_in_doorway([0,0,0],[0,0,0],r)
if __name__=='__main__':unittest.main()
