"""Written for next verification window; not run during current development."""
import json,sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.world import snapshot,manifest_revision
class WorldFreshness(unittest.TestCase):
 def test_old_pose_not_presented_as_current(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);now=time.time()
   w=snapshot(root,check={'checked_unix_s':now,'pose':{'observed_unix_s':now-10,'x':1,'y':2}})
   self.assertIsNone(w['measured_pose']);self.assertEqual(w['localization_quality'],'not_evaluated')
 def test_map_identity_is_distinct_from_pose(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder));(folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected','rectangle':[0,1,0,1]}));(folder/'manifest.json').write_text(json.dumps({'files':{'.pgm':{'sha256':'a'*64}}}))
   now=time.time();w=snapshot(root,check={'checked_unix_s':now,'loaded_map':{'prefix':'/other','sha256':'a'*64},'pose':{'observed_unix_s':now,'frame':'map','x':1,'y':2,'yaw':0,'source_age_s':.1}})
   self.assertFalse(w['map_identity_matches']);self.assertIsNotNone(w['measured_pose']);self.assertTrue(w['pose_available_is_not_accuracy_proof'])

 def test_incomplete_stale_and_nonfinite_pose_never_become_current(self):
  with tempfile.TemporaryDirectory() as d:
   now=time.time();base={'observed_unix_s':now,'frame':'map','x':1.,'y':2.,'yaw':.3,'source_age_s':.1}
   for changed in ({'yaw':None},{'x':float('nan')},{'frame':'odom'},
                   {'source_age_s':float('inf')},{'source_age_s':1.2},
                   {'source_age_s':-.2},{'observed_unix_s':now-2}):
    check={'checked_unix_s':now,'pose':dict(base,**changed)}
    result=snapshot(d,check=check)
    self.assertIsNone(result['measured_pose'],changed)
    json.dumps(result,allow_nan=False)

 def test_malformed_loaded_map_and_manifest_do_not_claim_identity_or_crash(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected'}))
   for files,loaded in [([],{'prefix':'/selected','sha256':'a'*64}),
                        ({'.pgm':{'sha256':True}},{'prefix':'/selected','sha256':True}),
                        ({'.pgm':{'sha256':'a'*64}},'not-an-object')]:
    (folder/'manifest.json').write_text(json.dumps({'files':files}))
    w=snapshot(root,current={'result':[]},check={'checked_unix_s':time.time(),'loaded_map':loaded,'pose':[]})
    self.assertIsNone(w['map_identity_matches']);self.assertIsNone(w['measured_pose'])
    json.dumps(w,allow_nan=False)

 def test_valid_identical_map_identity_is_reported_separately(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected'}))
   (folder/'manifest.json').write_text(json.dumps({'files':{'.pgm':{'sha256':'b'*64}}}))
   now=time.time();w=snapshot(root,check={'checked_unix_s':now,'loaded_map':{'prefix':'/selected','sha256':'b'*64,'mode':'localization'}})
   self.assertTrue(w['map_identity_matches']);self.assertIsNone(w['measured_pose'])
 def test_absurd_timestamp_or_pose_values_do_not_crash_or_become_live(self):
  with tempfile.TemporaryDirectory() as d:
   huge=10**1000;now=time.time()
   for check in ({'checked_unix_s':huge},
                 {'checked_unix_s':now,'pose':{'frame':'map','x':huge,'y':0,'yaw':0,'source_age_s':0,'observed_unix_s':now}},
                 {'checked_unix_s':now,'pose':{'frame':'map','x':0,'y':0,'yaw':0,'source_age_s':huge,'observed_unix_s':now}}):
    world=snapshot(d,check=check)
    self.assertIsNone(world['measured_pose'])

 def test_pose_newer_than_its_check_is_not_mixed_into_snapshot(self):
  with tempfile.TemporaryDirectory() as d:
   now=time.time()
   check={'checked_unix_s':now-.2,'pose':{'observed_unix_s':now-.1,'frame':'map','x':1,'y':2,'yaw':0,'source_age_s':.1}}
   self.assertIsNone(snapshot(d,check=check)['measured_pose'])

 def test_map_evidence_states_are_scoped_and_expire(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected'}))
   (folder/'manifest.json').write_text(json.dumps({'files':{'.pgm':{'sha256':'a'*64}}}))
   now=time.time()
   for loaded,stamp,status in [({'prefix':'/selected','sha256':'a'*64,'mode':'localization'},now,'match'),
                               ({'prefix':'/selected','sha256':'b'*64,'mode':'localization'},now,'mismatch'),
                               ({'prefix':'/selected','sha256':'a'*64,'mode':'localization'},now-6,'unavailable')]:
    w=snapshot(root,check={'checked_unix_s':stamp,'loaded_map':loaded})
    e=w['map_identity_evidence'];self.assertEqual(e['status'],status)
    self.assertFalse(e['pgm_hash_is_complete_map_version']);self.assertFalse(e['live_map_contents_verified']);self.assertFalse(e['localization_session_bound'])
    if status=='unavailable':self.assertIsNone(w['loaded_map']);self.assertIsNone(e['checked_unix_s'])

 def test_matching_file_is_not_reported_as_matching_localization_without_mode(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected'}))
   (folder/'manifest.json').write_text(json.dumps({'files':{'.pgm':{'sha256':'a'*64}}}))
   for mode,expected in [('localization',True),('mapping',False),('',None),(None,None),(True,None)]:
    with self.subTest(mode=mode):
     loaded={'prefix':'/selected','sha256':'a'*64,'mode':mode}
     w=snapshot(root,check={'checked_unix_s':time.time(),'loaded_map':loaded})
     self.assertIs(w['map_identity_matches'],expected)
     self.assertFalse(w['map_identity_evidence']['live_map_contents_verified'])
     self.assertFalse(w['map_identity_evidence']['localization_session_bound'])
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'   '}))
   w=snapshot(root,check={'checked_unix_s':time.time(),'loaded_map':{'prefix':'   ','sha256':'a'*64,'mode':'localization'}})
   self.assertIsNone(w['map_identity_matches'])

 def test_empty_selection_pointer_does_not_read_working_directory(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'search_environments').mkdir();(root/'search_environments/active.txt').write_text('  \n')
   self.assertEqual(snapshot(root)['selected_environment'],{})

 def test_map_image_origin_is_unknown_without_verified_yaml(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   # A valid looking origin in either selected environment metadata or a map
   # file is not evidence: snapshot() does not read or verify that file.
   (folder/'environment.json').write_text(json.dumps({'map_prefix':str(folder/'map'),'map_origin':[1,2,3]}))
   (folder/'manifest.json').write_text(json.dumps({'files':{'.yaml':{'sha256':'a'*64},'.pgm':{'sha256':'b'*64}}}))
   (folder/'map.yaml').write_text('origin: [-4.0, -3.0, 0.25]\n')
   selected=snapshot(root)['selected_environment']
   self.assertIsNone(selected['map_origin'])
   self.assertEqual(selected['map_origin_evidence']['status'],'not_evaluated')
   self.assertFalse(selected['map_origin_evidence']['usable_for_motion_authorization'])

 def test_mapping_start_is_not_promoted_to_confirmed_doorway(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected'}))
   (folder/'manifest.json').write_text(json.dumps({'files':{'.pgm':{'sha256':'a'*64}}}))
   home={'frame_id':'map','name':'mapping_start_region','pose':[1,2,.3],
         'map_prefix':'/selected','map_sha256':'a'*64}
   raw_home=json.dumps(home);(folder/'home.json').write_text(raw_home)
   selected=snapshot(root)['selected_environment'];ref=selected['mapping_start_reference']
   self.assertEqual((folder/'home.json').read_text(),raw_home)
   self.assertIsNone(selected['doorway_reference']);self.assertEqual(selected['doorway_reference_status'],'not_confirmed')
   self.assertEqual(ref['pose'],[1,2,.3]);self.assertTrue(ref['selected_manifest_pgm_matches'])
   self.assertFalse(ref['confirmed_doorway']);self.assertFalse(ref['on_disk_contents_verified'])
   self.assertFalse(ref['live_localization_map_verified']);self.assertFalse(ref['usable_for_motion_authorization'])
   home['map_sha256']='b'*64;(folder/'home.json').write_text(json.dumps(home))
   self.assertFalse(snapshot(root)['selected_environment']['mapping_start_reference']['selected_manifest_pgm_matches'])
   home['pose']=[1,2,True];(folder/'home.json').write_text(json.dumps(home))
   self.assertIsNone(snapshot(root)['selected_environment']['mapping_start_reference'])

 def test_manifest_revision_binds_map_metadata_and_labels_evidence(self):
  files={'.pgm':{'sha256':'a'*64},'.yaml':{'sha256':'b'*64},'.data':{'sha256':'c'*64}}
  first=manifest_revision(files)
  self.assertEqual(first,manifest_revision(dict(reversed(list(files.items())))))
  changed={**files,'.yaml':{'sha256':'d'*64}}
  self.assertNotEqual(first['digest'],manifest_revision(changed)['digest'])
  self.assertNotEqual(first['digest'],manifest_revision({k:v for k,v in files.items() if k!='.data'})['digest'])
  self.assertFalse(first['on_disk_contents_verified'])
  self.assertFalse(first['live_localization_map_verified'])
  self.assertFalse(first['usable_for_motion_authorization'])
  for bad in ({}, {'.pgm':{'sha256':'a'*64}},
              {**files,'.yaml':{'sha256':'not-a-digest'}},
              {**files,'.posegraph':{'sha256':None}}):
   self.assertIsNone(manifest_revision(bad))

 def test_manifest_revision_is_only_selected_metadata_not_loaded_proof(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);folder=root/'search_environments/bundle';folder.mkdir(parents=True)
   (folder.parent/'active.txt').write_text(str(folder))
   (folder/'environment.json').write_text(json.dumps({'map_prefix':'/selected'}))
   (folder/'manifest.json').write_text(json.dumps({'files':{'.yaml':{'sha256':'b'*64},'.pgm':{'sha256':'a'*64}}}))
   world=snapshot(root)
   self.assertIsNotNone(world['selected_environment']['manifest_revision'])
   self.assertIsNone(world['map_identity_matches'])
   self.assertIsNone(world['loaded_map'])

 def test_task_departure_is_validated_and_provenance_does_not_claim_current_pose(self):
  with tempfile.TemporaryDirectory() as d:
   current={'id':'task-a','result':{'task_id':'task-a','home':[0,0,0]}}
   task=snapshot(d,current=current)['current_task']
   self.assertEqual(task['return_pose'],[0,0,0])
   self.assertTrue(task['return_pose_evidence']['task_identity_bound'])
   self.assertFalse(task['return_pose_evidence']['current_position_verified'])
   self.assertFalse(task['return_pose_evidence']['map_revision_bound'])
   self.assertFalse(task['return_pose_evidence']['usable_for_motion_authorization'])
   for home in ([1,2], [1,2,float('nan')], {'x':1}, [True,0,0]):
    current['result']['home']=home
    self.assertIsNone(snapshot(d,current=current)['current_task']['return_pose'])
   current['result']={'task_id':'task-b','home':[1,2,3],'observation_summary':{'views':[{'pose':[1,2,3]}]}}
   mismatch=snapshot(d,current=current)['current_task']
   self.assertEqual(mismatch['result_task_binding'],'mismatch')
   self.assertIsNone(mismatch['return_pose']);self.assertIsNone(mismatch['last_task_views'])
   current['result']={'mapping_result':{'start_pose':[1,2,3]}}
   legacy=snapshot(d,current=current)['current_task']
   self.assertEqual(legacy['return_pose'],[1,2,3])
   self.assertEqual(legacy['result_task_binding'],'legacy_unbound')
   self.assertFalse(legacy['return_pose_evidence']['task_identity_bound'])
if __name__=='__main__':unittest.main()
