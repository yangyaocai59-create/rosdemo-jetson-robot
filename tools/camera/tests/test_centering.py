import sys,unittest,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import centering_angle,repeated_bottle
class Centering(unittest.TestCase):
 def test_left_right_and_cap(self):
  self.assertAlmostEqual(centering_angle([1,.1,0]),math.atan2(.1,1))
  self.assertAlmostEqual(centering_angle([1,-.1,0]),-math.atan2(.1,1))
  self.assertAlmostEqual(centering_angle([1,2,0]),math.radians(15))
 def test_invalid_ray(self):
  for p in ([0,1,0],[-1,0,0],[float('nan'),0,0]):
   with self.assertRaises(ValueError):centering_angle(p)
 def test_requested_threshold_and_stricter_override(self):
  now=10_000_000_000
  messages=[{'status':'ok','stamp_ns':now-i*300_000_000,'objects':[{'label':'bottle','confidence':.4,'depth_z_m':1.1,'box_xyxy':[260,220,285,282]}]} for i in range(3)]
  self.assertTrue(repeated_bottle(messages,now,.35))
  self.assertTrue(repeated_bottle(messages,now))
  self.assertFalse(repeated_bottle(messages,now,.6))
if __name__=='__main__':unittest.main()
