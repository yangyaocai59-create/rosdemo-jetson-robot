import copy,json,sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.policy import load,POLICY,target_name,effective_search_policy,snapshot as policy_snapshot
from dataclasses import FrozenInstanceError
from framework.contracts import proposal,classify
from framework.observation import ViewLedger
from framework.world import snapshot
from framework.announcements import Queue
class Foundation(unittest.TestCase):
 def test_plans_are_proposals(self):
  for target in ['bottle','apple','cup','book']:
   p=proposal('find_object',target);self.assertFalse(p['motion_submitted']);self.assertTrue(p['requires_confirmation']);self.assertEqual(p['target'],target)
 def test_unknown_skills_and_targets(self):
  for action,target in [('shell',None),('find_object','person'),('cmd_vel',None)]:
   with self.assertRaises(ValueError):proposal(action,target)
 def test_fault_never_auto_returns(self):
  for error in ['Base fault: HEALTH_MANAGER','Stale pose','Fresh camera detections lost','Independent supervisor stopped']:
   self.assertFalse(classify(error,stopped=True)['return_allowed'])
  self.assertEqual(classify('x',stopped=False)['code'],'STOP_UNVERIFIED')
 def test_policy_rejects_unsafe_and_invalid_overrides(self):
  for key,value in [('confirmation_confidence',.1),('max_seconds',700),('depth_max_m',float('nan')),('confirmation_frames',True),('use_historical_targets',True)]:
   p=copy.deepcopy(POLICY);p['search'][key]=value
   with tempfile.TemporaryDirectory() as d:
    f=Path(d)/'policy.json';f.write_text(json.dumps(p))
    with self.assertRaises(ValueError):load(f)
 def test_two_frame_configuration_is_consistent_and_bounded(self):
  self.assertEqual(POLICY['search']['recognition']['mode'],'two_frame_class')
  for section,key,value in [('recognition','required_frames',3),('recognition','require_depth',True),('recognition','max_frame_age_s',float('nan')),('capture','require_target_map_position',True),('capture','use_confirmation_frames',False)]:
   p=copy.deepcopy(POLICY);p['search'][section][key]=value
   with tempfile.TemporaryDirectory() as d:
    f=Path(d)/'policy.json';f.write_text(json.dumps(p))
    with self.assertRaises(ValueError):load(f)
 def test_effective_policy_distinguishes_legacy_count_and_is_immutable(self):
  p=copy.deepcopy(POLICY);p['search']['confirmation_frames']=7
  effective=effective_search_policy(p)
  self.assertEqual(effective.required_frames,2)
  self.assertFalse(effective.require_depth);self.assertFalse(effective.require_centering)
  self.assertFalse(effective.require_target_map_position)
  with self.assertRaises(FrozenInstanceError):effective.required_frames=3
  self.assertEqual(policy_snapshot()['effective_search']['required_frames'],2)
  from skills.search_adapter import make_search_skills
  adapter=make_search_skills(lambda *a,**kw:None,lambda:None,'delegate',policy=effective)
  self.assertIs(adapter.policy,effective)
  self.assertEqual(adapter.policy.required_frames,policy_snapshot()['effective_search']['required_frames'])
  p['search']['recognition']['mode']='strict';p['search']['capture']['mode']='strict'
  legacy=effective_search_policy(p)
  self.assertEqual(legacy.required_frames,7)
  self.assertTrue(legacy.require_depth);self.assertTrue(legacy.require_centering)
  p['search']['recognition']['mode']='unknown'
  with self.assertRaises(ValueError):effective_search_policy(p)
 def test_search_contract_uses_new_step_with_explicit_legacy_alias(self):
  from framework.contracts import SKILLS
  search=SKILLS['find_object']
  self.assertIn('confirm_target',search['steps'])
  self.assertNotIn('center_and_confirm',search['steps'])
  self.assertEqual(search['legacy_step_aliases']['center_and_confirm'],'confirm_target')
 def test_views_require_samples_and_do_not_imply_coverage(self):
  a=ViewLedger();self.assertFalse(a.add([0,0,0],[1,1,2]));self.assertFalse(a.seen([0,0,0]));a.add([0,0,0],[1,2,3]);self.assertTrue(a.seen([.1,0,.1]));self.assertFalse(a.seen([0,0,1]));self.assertFalse(a.summary()['complete_visual_coverage']);self.assertFalse(ViewLedger().seen([0,0,0]))
 def test_world_never_claims_old_pose_is_live(self):
  with tempfile.TemporaryDirectory() as d:
   w=snapshot(d,check={'checked_unix_s':time.time()-100,'pose':{'x':3}})
   self.assertTrue(w['observation_stale']);self.assertIsNone(w['live_observation']);self.assertFalse(w['historical_target_positions_used'])
 def test_announcement_dedup_expiry_and_recording(self):
  q=Queue();now=time.time()+1
  def e(seq,code='progress',expires=90):return {'sequence':seq,'unix_s':now,'code':code,'announcement':{'text':'hello','expires_unix_s':now+expires,'priority':'normal'}}
  q.receive([e(1),e(2)],now);self.assertEqual(len(q.pending),1);q.receive([e(2)],now);self.assertEqual(len(q.pending),1)
  self.assertIsNone(q.pop(recording=True,now=now));self.assertEqual(q.pop(now=now)['sequence'],2)
  q.receive([e(3,expires=-1)],now);self.assertIsNone(q.pop(now=now))
 def test_announcement_restart_does_not_replay(self):
  q=Queue();q.receive([{'sequence':100,'unix_s':q.started-10,'announcement':{'expires_unix_s':q.started+90}}]);self.assertEqual(q.pending,[])
