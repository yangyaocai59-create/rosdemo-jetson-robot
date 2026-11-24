import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.resource_trend import ResourceTrend
class Trends(unittest.TestCase):
 def test_bounded_interval_and_copy(self):
  t=ResourceTrend(capacity=2,interval_s=30)
  s={'checked_unix_s':100,'temperature_c':{'cpu':40,'invalid':float('nan')}}
  t.observe(s,0);self.assertEqual(len(t.observe(s,1)['samples']),1)
  t.observe(s,31);r=t.observe(s,62);self.assertEqual(len(r['samples']),2)
  r['samples'][0]['max_temperature_c']=999
  self.assertEqual(t.observe(s,63)['samples'][0]['max_temperature_c'],40)
  self.assertFalse(r['continuous_monitoring'])
 def test_invalid_telemetry_is_unknown_without_crashing_status(self):
  t=ResourceTrend()
  row=t.observe({'checked_unix_s':float('inf'),'memory_available_mib':True,
                 'disk_free_gib':10**1000,'temperature_c':{'bad':10**1000,'cpu':42}},0)['samples'][0]
  self.assertEqual(row,{'checked_unix_s':None,'memory_available_mib':None,
                        'disk_free_gib':None,'max_temperature_c':42})
  missing=ResourceTrend().observe({'temperature_c':None},0)['samples'][0]
  self.assertIsNone(missing['max_temperature_c'])
  with self.assertRaises(ValueError):t.observe({},float('nan'))
if __name__=='__main__':unittest.main()
