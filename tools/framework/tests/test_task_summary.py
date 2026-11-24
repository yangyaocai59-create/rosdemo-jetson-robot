"""New presentation cases; added but not executed during the no-test phase."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.task_summary import summary
class SummaryTests(unittest.TestCase):
 def test_cleanup_failure_does_not_look_ready(self):
  task={'task':'find_object','state':'finished','result':{'stopped_verified':True,'cleanup_errors':[{'step':'cancel_navigation'}]}}
  s=summary(task)
  self.assertEqual(s['checks'][1]['status'],'已确认')
  self.assertIn('导航取消未确认',s['next_step'])
 def test_target_photo_and_position_are_separate_facts(self):
  r={'returned':True,'stopped_verified':True,'photo':None,'capture_warning':'无合格照片',
     'perception_result':{'target_confirmed':True,'map_position_confirmed':None}}
  s=summary({'task':'find_object','state':'finished','result':r})
  checks={item['name']:item['status'] for item in s['checks']}
  self.assertEqual(checks['目标识别'],'已确认');self.assertEqual(checks['地图坐标'],'无证据')
  self.assertEqual(checks['确认照片'],'未确认');self.assertEqual(checks['停车'],'已确认')
  old={'returned':True,'stopped_verified':True,'perception_result':{'recognized_and_photographed':False}}
  checks={item['name']:item['status'] for item in summary({'task':'find_object','state':'finished','result':old})['checks']}
  self.assertEqual(checks['目标识别'],'无证据')
 def test_partial_not_full_success(self):
  t={'task':'map_room','state':'finished','result':{'saved':True,'mapping_complete':False,'returned':True,'stopped_verified':True,'mapping_result':{'mapping_finish_reason':'unreachable_or_persistently_blocked'}}}
  s=summary(t)
  self.assertEqual(s['checks'][1]['status'],'未完成');self.assertIn('没有安全',s['mapping_finish_description']);self.assertFalse(s['automatic_retry'])
 def test_old_nested_fault_visible_without_mutation(self):
  t={'task':'map_room','state':'finished','result':{'stopped_verified':True,'mapping_result':{'state':'FAULT','reason':'Base fault: HEALTH_MANAGER'}}}
  s=summary(t);self.assertEqual(s['failure']['code'],'BASE_FAULT');self.assertNotIn('error',t['result'])
 def test_active_has_no_final_proof(self):
  s=summary({'task':'find_object','state':'preparing'})
  self.assertTrue(all(x['status']=='尚未确认' for x in s['checks']));self.assertIsNone(s['failure'])
 def test_no_photo_not_absence_of_target(self):
  s=summary({'task':'find_object','state':'finished','result':{'returned':True,'stopped_verified':True}})
  self.assertIn('不代表',s['next_step']);self.assertEqual(s['checks'][0]['status'],'未确认')
 def test_unsaved_map_has_no_load_advice(self):
  s=summary({'task':'map_room','state':'finished','result':{'saved':False,'returned':True,'stopped_verified':True}})
  self.assertIn('不能使用本轮地图',s['next_step']);self.assertNotIn('地图已保存',s['next_step'])
 def test_diagnostics_are_evidence_and_stop_is_never_assumed(self):
  r={'returned':True,'stopped_verified':True,'observation_diagnostics':[{'candidate_frames':3,'candidate_no_usable_depth_frames':3,'confirmation_eligible_frames':0,'confirmed':False}]}
  s=summary({'task':'find_object','state':'finished','result':r})
  self.assertIn('无符合范围的深度',s['explanation']);self.assertIn('深度',s['next_step'])
  r['observation_diagnostics'][0].update(candidate_no_usable_depth_frames=0,confirmation_eligible_frames=1)
  self.assertIn('连续确认',summary({'task':'find_object','state':'finished','result':r})['explanation'])
  r.update(stopped_verified=False,error='error',error_detail={'code':'CAPTURE_FAILED','module':'capture','reason':'CAPTURE_PROCESS_FAILED'})
  s=summary({'task':'find_object','state':'finished','result':r})
  self.assertIn('现场确认车辆停止',s['next_step']);self.assertEqual(s['checks'][1]['status'],'未确认')
  r['stopped_verified']=True;s=summary({'task':'find_object','state':'finished','result':r})
  self.assertIn('拍照程序',s['explanation']);self.assertIn('磁盘空间',s['next_step'])
 def test_failed_return_is_not_asserted_as_obstruction(self):
  r={'returned':False,'stopped_verified':True,'error':'Action timed out','phase':'return','error_detail':{'code':'RETURN_FAILED','module':'navigation','reason':'ACTION_TIMEOUT'}}
  s=summary({'task':'find_object','state':'finished','result':r})
  self.assertIn('原因需核对',s['explanation']);self.assertIn('出发点',s['next_step']);self.assertFalse(s['automatic_retry'])
if __name__=='__main__':unittest.main()
