import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_result import describe,render
class Result(unittest.TestCase):
 def report(self,**kw):return dict(dict(error=None,returned=True,stopped_verified=True,photo=None),**kw)
 def test_success_requires_return_and_stop(self):
  self.assertEqual(describe(self.report(photo={'saved':'photo'}))['code'],'success')
  self.assertEqual(describe(self.report(photo={'saved':'photo'},returned=False))['code'],'incomplete')
  self.assertEqual(describe(self.report(photo={'saved':'photo'},stopped_verified=False))['code'],'stop_unverified')
 def test_not_found_is_not_success(self):self.assertEqual(describe(self.report())['code'],'not_found')
 def test_error_categories(self):
  for error,phase,code in [('Fresh camera detections lost','search','camera_unavailable'),('Navigation failed','return','return_failed'),('Capture failed','search','capture_failed'),('Independent supervisor stopped','search','safety_stop'),('Operator interrupted','return','interrupted')]:
   self.assertEqual(describe(self.report(error=error,phase=phase))['code'],code)
 def test_summary_preserves_error_and_photo(self):
  text=render(self.report(error='raw detail',photo={'saved':'/a/photo'}),Path('/a/run'))
  self.assertIn('raw detail',text);self.assertIn('/a/photo',text);self.assertIn('/a/run/result.json',text)
