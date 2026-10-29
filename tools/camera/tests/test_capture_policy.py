import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import valid_bottle,photo_validation_error
class CapturePolicy(unittest.TestCase):
 def setUp(self):
  self.stamp=1793253964884566406
  self.frame={'status':'ok','stamp_ns':self.stamp,'objects':[{'label':'bottle','confidence':.5830078125,'box_xyxy':[341,136,360,189],'depth_z_m':1.292}]}
  self.meta={'position_status':'estimated','target_near_image_edge':False,'source_stamp_ns':self.stamp,'detections':self.frame}
 def test_recorded_frame_passes_requested_threshold(self):
  self.assertIsNotNone(valid_bottle(self.frame,self.stamp));self.assertIsNone(photo_validation_error(self.meta))
 def test_wait_for_next_qualifying_frame(self):
  self.frame['objects'][0]['confidence']=.349
  good=copy.deepcopy(self.frame);good['stamp_ns']+=100000000;good['objects'][0]['confidence']=.35
  accepted=[d for d in [self.frame,good] if valid_bottle(d,good['stamp_ns'])]
  self.assertEqual(accepted,[good]);self.meta.update(detections=good,source_stamp_ns=good['stamp_ns']);self.assertIsNone(photo_validation_error(self.meta))
 def test_missing_tf_edge_and_old_frame_remain_rejected(self):
  self.meta['position_status']='unavailable';self.assertEqual(photo_validation_error(self.meta),'map position unavailable')
  self.meta['position_status']='estimated';self.meta['target_near_image_edge']=True;self.assertEqual(photo_validation_error(self.meta),'target near image edge')
  self.frame['objects'][0]['confidence']=.9;self.assertIsNone(valid_bottle(self.frame,self.stamp+1000000001))
if __name__=='__main__':unittest.main()
