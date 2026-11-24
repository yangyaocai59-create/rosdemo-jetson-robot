import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from observation_diagnostics import summarize_window

class ObservationDiagnostics(unittest.TestCase):
 def test_candidate_depth_and_freshness_are_distinct(self):
  now=10_000_000_000
  def frame(stamp,z):
   return {'status':'ok','stamp_ns':stamp,'objects':[{'label':'bottle','confidence':0.8,'depth_z_m':z,'box_xyxy':[50,50,100,150]}]}
  good=frame(now-100_000_000,0.8);missing=frame(now-200_000_000,None);old=frame(now-3_000_000_000,0.8)
  result=summarize_window([good,good,missing,old],now,'bottle')
  self.assertEqual(result['candidate_frames'],2)
  self.assertEqual(result['candidate_no_usable_depth_frames'],1)
  self.assertEqual(result['confirmation_eligible_frames'],2)
  self.assertEqual(result['required_confirmation_frames'],2)
  self.assertEqual(result['recognition_mode'],'two_frame_class')

if __name__=='__main__':unittest.main()
