"""New tests written only; awaiting next authorized validation window."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.stream_timing import StreamTiming
class Timing(unittest.TestCase):
 def test_rate_gap_and_stamp_diagnostics(self):
  t=StreamTiming();t.observe('scan',1.,1100000000,1000000000);t.observe('scan',1.1,1200000000,1000000000);t.observe('scan',1.4,1500000000,900000000)
  r=t.summary(1.5,1600000000)['scan']
  self.assertAlmostEqual(r['received_hz'],5);self.assertAlmostEqual(r['max_receive_gap_s'],.3);self.assertEqual(r['duplicate_source_stamps'],1);self.assertEqual(r['regressed_source_stamps'],1);self.assertFalse(r['latency_is_network_only'])
 def test_invalid_latest_stamp_does_not_reuse_old(self):
  t=StreamTiming();t.observe('camera',1,1000000000,900000000);t.observe('camera',2,2000000000,None)
  r=t.summary(2,2000000000)['camera'];self.assertIsNone(r['source_age_s']);self.assertEqual(r['missing_or_invalid_source_stamps'],1)
 def test_single_sample_has_no_frequency(self):
  t=StreamTiming();t.observe('state',1,1000000000)
  self.assertIsNone(t.summary(1,1000000000)['state']['received_hz'])
if __name__=='__main__':unittest.main()
