import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.power_status import assess

class PowerStatus(unittest.TestCase):
 def sample(self,state='1',flags='1',mv='11500'):
  return {'received_unix_s':100.,'values':{'state':state,'flags':flags,'motor_bus_mv':mv,'low_threshold_mv':'0','critical_threshold_mv':'0'}}
 def test_monitor_only_is_not_claimed_as_full_battery(self):
  p=assess(self.sample(),101);self.assertEqual(p['status'],'monitor_only');self.assertEqual(p['voltage_v'],11.5)
  self.assertFalse(p['soc_known']);self.assertIn('不能推算电池余量',p['message'])
 def test_device_reported_low_and_measurement_fault_are_separate(self):
  self.assertEqual(assess(self.sample('3','7'),101)['status'],'reported_low')
  self.assertEqual(assess(self.sample('4','11'),101)['status'],'reported_critical')
  self.assertEqual(assess(self.sample('5','17'),101)['status'],'measurement_fault')
 def test_stale_missing_future_and_bad_values_cannot_look_normal(self):
  self.assertEqual(assess(self.sample(),103)['status'],'stale')
  self.assertEqual(assess(self.sample(),99)['status'],'stale')
  self.assertEqual(assess(None,101)['status'],'unavailable')
  self.assertEqual(assess(self.sample(mv='bad'),101)['status'],'unavailable')

if __name__=='__main__':unittest.main()
