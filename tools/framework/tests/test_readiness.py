import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.readiness import summarize,map_identity_issue,search_startup_issue,mapping_conflicts
class Readiness(unittest.TestCase):
 def test_mapping_requires_existing_vision_and_base_to_exit(self):
  self.assertEqual(mapping_conflicts([]),[])
  self.assertEqual(len(mapping_conflicts(['d455','rosdemo_base_driver'])),2)
  self.assertEqual(len(mapping_conflicts(['rosdemo_object_detector'])),1)
 def test_failed_owned_startup_blocks_search_but_not_manual_external_stack(self):
  failed={'components':{'stack':{}},'mode':'standby','state':'degraded','error':'TF超时'}
  self.assertIsNotNone(search_startup_issue(failed,'find_bottle'))
  self.assertIsNotNone(search_startup_issue({'components':{'stack':{}},'mode':'search','state':'starting'},'find_bottle'))
  self.assertIsNone(search_startup_issue({'components':{'stack':{},'vision':{}},'mode':'search','state':'services_started'},'find_bottle'))
  self.assertIsNone(search_startup_issue({'components':{},'mode':'standby','state':'standby'},'find_bottle'))
 def test_waiting_component_is_not_reported_as_standby(self):
  r=dict(mode='standby',requested_mode='search',components={},state='starting',note='等待导航就绪')
  self.assertEqual(summarize(r,{},100),dict(state='starting',message='等待导航就绪',check_task=None))
 def test_startup_and_stale_not_ready(self):
  r=dict(mode='search',components={'stack':{'started_unix_s':100}},state='services_started')
  self.assertEqual(summarize(r,{},101)['state'],'starting')
  self.assertEqual(summarize(r,{},160)['state'],'unchecked')
  check=dict(task='find_bottle',checked_unix_s=159,ready=True)
  self.assertEqual(summarize(r,check,160)['state'],'ready')
  self.assertEqual(summarize(r,check,171)['state'],'unchecked')
  r['components']['stack']['started_unix_s']=160
  self.assertEqual(summarize(r,check,161)['state'],'starting')
 def test_mode_specific_and_failure(self):
  r=dict(mode='localization',components={},state='services_started')
  self.assertEqual(summarize(r,{},100)['check_task'],'return_home')
  c=dict(task='find_bottle',checked_unix_s=99,ready=True)
  self.assertEqual(summarize(r,c,100)['state'],'unchecked')
  c.update(task='return_home',ready=False,issues=['base fault'])
  self.assertEqual(summarize(r,c,100)['state'],'blocked')
  r['state']='degraded';self.assertEqual(summarize(r,c,100)['state'],'failed')
 def test_map_identity(self):
  selected={'map_prefix':'/new','sha256':'a'*64}
  # Structure matches preflight.py's reported mode, resolved prefix, and
  # on-disk PGM digest. This is not a hash of the live occupancy grid.
  loaded={'prefix':'/new','sha256':'a'*64,'mode':'localization'}
  self.assertIsNone(map_identity_issue(selected,loaded))
  self.assertIsNotNone(map_identity_issue(selected,dict(loaded,prefix='/old')))
  self.assertIsNotNone(map_identity_issue(selected,dict(loaded,sha256='b'*64)))
  self.assertIsNotNone(map_identity_issue(selected,None))
  self.assertIsNone(map_identity_issue(None,None))

 def test_missing_or_invalid_map_identity_never_matches_itself(self):
  for identity in ({}, {'map_prefix':'/new'}, {'map_prefix':'/new','sha256':None},
                   {'map_prefix':'/new','sha256':'not-a-sha256'},
                   {'map_prefix':' ','sha256':'a'*64}):
   self.assertIsNotNone(map_identity_issue(identity,{'prefix':identity.get('map_prefix'),
                                                     'sha256':identity.get('sha256'),
                                                     'mode':'localization'}),identity)
  selected={'map_prefix':'/new','sha256':'a'*64}
  for invalid in ({'prefix':'/new','sha256':'a'*64},
                  {'prefix':'/new','sha256':'a'*64,'mode':'mapping'},
                  {'prefix':'/new','sha256':'a'*64,'mode':''},
                  {'prefix':'/new','sha256':None,'mode':'localization'},
                  {'prefix':' ','sha256':'a'*64,'mode':'localization'}):
   self.assertIsNotNone(map_identity_issue(selected,invalid),invalid)
if __name__=='__main__':unittest.main()
