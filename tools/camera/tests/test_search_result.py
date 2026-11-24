import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_result import describe,render
class Result(unittest.TestCase):
 def report(self,**kw):return dict(dict(error=None,returned=True,stopped_verified=True,photo=None),**kw)
 def test_success_requires_return_and_stop(self):
  self.assertEqual(describe(self.report(photo={'saved':'photo'},perception_result={'target_confirmed':True,'map_position_confirmed':True}))['code'],'success')
  self.assertEqual(describe(self.report(photo={'saved':'photo'}))['code'],'capture_unconfirmed_returned')
  self.assertEqual(describe(self.report(photo={'saved':'photo'},returned=False))['code'],'incomplete')
  self.assertEqual(describe(self.report(photo={'saved':'photo'},stopped_verified=False))['code'],'stop_unverified')
 def test_not_found_is_not_success(self):self.assertEqual(describe(self.report())['code'],'not_found')
 def test_error_categories(self):
  for error,phase,code in [('Fresh camera detections lost','search','camera_unavailable'),('Navigation failed','return','return_failed'),('Capture failed','search','capture_failed'),('Independent supervisor stopped','search','safety_stop'),('Operator interrupted','return','interrupted')]:
   self.assertEqual(describe(self.report(error=error,phase=phase))['code'],code)
 def test_summary_preserves_error_and_photo(self):
  text=render(self.report(error='raw detail',photo={'saved':'/a/photo'}),Path('/a/run'))
  self.assertIn('raw detail',text);self.assertIn('/a/photo',text);self.assertIn('/a/run/result.json',text)
 def test_typed_results_match_framework_message(self):
  from framework.errors import TYPED_FAILURES
  from framework.result_contract import normalize
  for code,(module,_,_) in TYPED_FAILURES.items():
   r=self.report(error='本地化后的错误详情',error_detail={'code':code,'module':module})
   self.assertEqual(describe(r)['message'],normalize(r,'find_object')['failure']['message'])
   r['stopped_verified']=False
   self.assertEqual(describe(r)['code'],'stop_unverified')
