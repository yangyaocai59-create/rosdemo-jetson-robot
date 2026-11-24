"""Pending verification: facts remain distinct from permissions."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.result_contract import normalize,CONTRACT,validate_terminal
class ContractTests(unittest.TestCase):
 def test_partial_and_not_found_are_not_none(self):
  base={'returned':True,'stopped_verified':True}
  r=normalize(dict(base,saved=True,mapping_complete=False),'map_room');self.assertEqual(r['failure']['code'],'MAP_PARTIAL');self.assertEqual(r['failure']['severity'],'warning');self.assertFalse(r['failure']['return_allowed'])
  self.assertEqual(normalize(base,'find_object')['failure']['code'],'TARGET_NOT_CONFIRMED')
 def test_nested_fault_and_stop_priority(self):
  raw={'mapping_result':{'state':'FAULT','reason':'Base fault: HEALTH_MANAGER'},'stopped_verified':True}
  self.assertEqual(normalize(raw,'map_room')['failure']['module'],'base');self.assertNotIn('error',raw)
  raw['stopped_verified']=False;self.assertEqual(normalize(raw,'map_room')['failure']['code'],'STOP_UNVERIFIED')
 def test_malformed_stop_evidence_rejected(self):
  for value in ([],None,{'stopped_verified':'true'},{'returned':1},{'photo':[]},{'error':{}}):
   with self.assertRaises(ValueError):validate_terminal(value)
  self.assertEqual(validate_terminal({'stopped_verified':False}),{'stopped_verified':False})
 def test_schema_is_not_ros_action_implementation(self):
  self.assertFalse(CONTRACT['ros_action_servers_implemented']);self.assertFalse(CONTRACT['proposals_execute_motion'])
 def test_visual_photo_does_not_require_map_position(self):
  from framework.result_contract import capture_confirmation
  from camera.search_result import describe
  r={'returned':True,'stopped_verified':True,'photo':{'saved':'a.jpg','capture_mode':'visual_evidence','confirmation_rule':'two_distinct_frames'},'perception_result':{'target_confirmed':True,'depth_available':False,'map_position_confirmed':False}}
  self.assertTrue(capture_confirmation(r));n=normalize(r,'find_object')
  self.assertEqual(n['failure']['code'],'NONE');self.assertFalse(n['capabilities_result']['depth_available']);self.assertFalse(n['capabilities_result']['map_position_confirmed'])
  self.assertEqual(describe(r)['code'],'success');self.assertIn('坐标不可用',describe(r)['message'])
  for photo in ({'saved':'a.jpg','capture_mode':'visual_evidence'}, {'saved':'a.jpg'}):
   r['photo']=photo;self.assertIsNot(capture_confirmation(r),True)
  r['photo']={'saved':'a.jpg','capture_mode':'visual_evidence','confirmation_rule':'two_distinct_frames'}
  r['perception_result']['target_confirmed']=False;self.assertFalse(capture_confirmation(r))
 def test_target_confirmed_but_photo_failed_is_reported_separately(self):
  from camera.search_result import describe
  from framework.task_summary import summary
  r={'returned':True,'stopped_verified':True,'photo':None,'perception_result':{'target_confirmed':True,'map_position_confirmed':False}}
  self.assertEqual(normalize(r,'find_object')['failure']['code'],'CAPTURE_FAILED')
  self.assertEqual(describe(r)['code'],'capture_failed')
  self.assertIn('已识别目标',summary({'state':'finished','task':'find_object','result':r})['explanation'])
if __name__=='__main__':unittest.main()
