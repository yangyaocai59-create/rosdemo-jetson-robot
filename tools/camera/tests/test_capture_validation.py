import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from capture_validation import require_photo
from framework.errors import TaskError
from framework.result_contract import normalize
class CaptureValidation(unittest.TestCase):
 def metadata(self,stamp=10_000_000_000):
  return {'position_status':'estimated','source_stamp_ns':stamp,'detections':{
   'status':'ok','stamp_ns':stamp,'objects':[{'label':'bottle','confidence':.5,
   'depth_z_m':1.,'box_xyxy':[100,100,200,200]}]}}
 def test_fresh_photo_accepted(self):
  self.assertTrue(require_photo(self.metadata(),'bottle',10_100_000_000)['confirmed'])
 def test_future_and_expired_photo_rejected(self):
  for now,reason in ((9_999_999_999,'PHOTO_TIMESTAMP_INVALID'),(15_000_000_001,'PHOTO_STALE')):
   with self.subTest(now=now),self.assertRaises(TaskError) as caught:
    require_photo(self.metadata(),'bottle',now)
   self.assertEqual(caught.exception.detail['reason'],reason)
 def test_malformed_photo_always_has_structured_failure(self):
  for meta in (None,[],self.metadata(True),self.metadata('bad'),dict(self.metadata(),detections={'status':'ok','stamp_ns':10_000_000_000,'objects':[None]})):
   with self.subTest(meta=meta),self.assertRaises(TaskError):require_photo(meta,'bottle',10_000_000_000)
 def test_structured_error_survives_changed_human_text(self):
  with self.assertRaises(TaskError) as caught:require_photo({'position_status':'unavailable'},'bottle',100)
  e=caught.exception
  self.assertEqual(e.detail['reason'],'PHOTO_POLICY_REJECTED')
  r=normalize({'error':'任意语言的报错','error_detail':e.detail,'stopped_verified':True},'find_object')
  self.assertEqual(r['failure']['code'],'CAPTURE_FAILED');self.assertEqual(r['failure']['source'],'typed_executor_error')
  r=normalize({'error':'任意语言的报错','error_detail':e.detail,'stopped_verified':False},'find_object')
  self.assertEqual(r['failure']['code'],'STOP_UNVERIFIED')
if __name__=='__main__':unittest.main()
