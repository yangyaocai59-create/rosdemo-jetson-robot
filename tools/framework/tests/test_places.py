import fcntl,sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.places import Places
class PlaceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=Places(self.tmp.name)
  now=time.time()
  self.check={'ready':True,'checked_unix_s':now,'pose':{'x':0.,'y':0.,'yaw':0.,'frame':'map','source_age_s':0.01,'observed_unix_s':now},'loaded_map':{'prefix':'/map','sha256':'a'*64,'mode':'localization'}}
 def test_confirmed_place_map_bound_not_search_target(self):
  row=self.p.add('门口',self.check,True);self.assertEqual(row['map_sha256'],'a'*64);self.assertFalse(row['used_for_object_search']);self.assertEqual(len(self.p.rows()),1)
  self.assertEqual(row['map_binding_scope'],'preflight_reported_pgm_sha256_only')
  self.assertFalse(row['complete_map_revision_verified']);self.assertFalse(row['live_map_contents_verified']);self.assertFalse(row['usable_as_navigation_goal'])
 def test_requires_confirmation(self):
  with self.assertRaises(ValueError):self.p.add('门口',self.check)
 def test_stale_refused(self):
  self.check['checked_unix_s']-=10
  with self.assertRaises(ValueError):self.p.add('门口',self.check,True)
 def test_unknown_identity_and_duplicate_refused(self):
  self.p.add('门口',self.check,True)
  with self.assertRaises(ValueError):self.p.add('门口',self.check,True)
  self.check['loaded_map']={}
  with self.assertRaises(ValueError):self.p.add('桌子',self.check,True)
 def test_source_pose_must_be_current_and_in_map_frame(self):
  for changes in ({'frame':'odom'},{'frame':None},{'source_age_s':1.1},
                  {'source_age_s':-.2},{'source_age_s':float('nan')},{'source_age_s':10**1000},
                  {'observed_unix_s':time.time()+10},{'observed_unix_s':None}):
   with self.subTest(changes=changes):
    old=self.check['pose'];self.check['pose']=dict(old,**changes)
    with self.assertRaises(ValueError):self.p.add('桌子',self.check,True)
    self.check['pose']=old
 def test_map_identity_and_ready_must_be_valid(self):
  for digest in ('abc',True,'z'*64,''):
   with self.subTest(digest=digest):
    self.check['loaded_map']['sha256']=digest
    with self.assertRaises(ValueError):self.p.add('桌子',self.check,True)
  self.check['loaded_map']['sha256']='a'*64
  self.check['ready']='yes'
  with self.assertRaises(ValueError):self.p.add('桌子',self.check,True)
 def test_pose_after_its_check_is_not_used_to_save_place(self):
  self.check['checked_unix_s']=time.time()-0.1
  self.check['pose']['observed_unix_s']=time.time()
  with self.assertRaises(ValueError):self.p.add('门口',self.check,True)
 def test_corrupt_place_records_are_not_overwritten(self):
  self.p.path.parent.mkdir(parents=True,exist_ok=True)
  for raw in ('{}','[{}]','{"x":1}'):
   self.p.path.write_text(raw)
   with self.assertRaises(ValueError):self.p.add('门口',self.check,True)
   self.assertEqual(self.p.path.read_text(),raw)

 def test_independent_writer_cannot_lose_an_inflight_update(self):
  self.p.path.parent.mkdir(parents=True,exist_ok=True)
  with (self.p.path.parent/'.places.lock').open('a+b') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   with self.assertRaisesRegex(ValueError,'正在更新'):
    Places(self.tmp.name).add('门口',self.check,True)
   self.assertFalse(self.p.path.exists())
  Places(self.tmp.name).add('门口',self.check,True)
  Places(self.tmp.name).add('桌子',self.check,True)
  self.assertEqual({r['name'] for r in self.p.rows()},{'门口','桌子'})
