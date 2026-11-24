import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import valid_object,object_candidate,repeated_object,photo_validation_error
class GenericTarget(unittest.TestCase):
 def message(self,label='apple',confidence=.5,z=1):return {'status':'ok','stamp_ns':10_000_000_000,'image_width':1280,'image_height':720,'objects':[{'label':label,'confidence':confidence,'depth_z_m':z,'box_xyxy':[700,200,740,250]}]}
 def test_class_and_resolution(self):
  m=self.message();self.assertIsNotNone(valid_object(m,m['stamp_ns'],'apple'));self.assertIsNone(valid_object(m,m['stamp_ns'],'bottle'))
 def test_no_depth_is_candidate_not_confirmation(self):
  m=self.message(z=None);self.assertIsNotNone(object_candidate(m,m['stamp_ns'],'apple'));self.assertIsNone(valid_object(m,m['stamp_ns'],'apple'))
 def test_continuity_and_photo_same_policy(self):
  m=self.message();frames=[dict(m,stamp_ns=m['stamp_ns']-i*100_000_000) for i in range(3)]
  self.assertTrue(repeated_object(frames,m['stamp_ns'],'apple'))
  meta={'position_status':'estimated','target_near_image_edge':False,'source_stamp_ns':m['stamp_ns'],'detections':m}
  self.assertIsNone(photo_validation_error(meta,'apple'));self.assertIsNotNone(photo_validation_error(meta,'bottle'))
 def test_multiple_targets_do_not_claim_unique_identity(self):
  m=self.message();m['objects']*=2;self.assertIsNone(valid_object(m,m['stamp_ns'],'apple'))
