import copy,json,sys,tempfile,unittest
from pathlib import Path
import cv2,numpy as np,yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from prepare_object_search import environment_only,prepare

class FreshSearch(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  prefix=Path(self.temp.name)/'room'
  cv2.imwrite(str(prefix)+'.pgm',np.full((10,10),255,np.uint8))
  Path(str(prefix)+'.yaml').write_text(yaml.safe_dump({'image':'room.pgm','mode':'trinary','resolution':.5,'origin':[0,0,0],'negate':0,'free_thresh':.25,'occupied_thresh':.65}))
  self.environment={'mode':'rectangle','map_prefix':str(prefix),'rectangle':[0,5,0,5],'start_pose':[0,0,0]}
 def test_history_cannot_influence_route(self):
  poisoned=copy.deepcopy(self.environment)
  poisoned.update(last_pose=[99,99,3],visited_viewpoints=[{'x':1.75,'y':1.75}],visited=[[1.75,1.75,0]],stations=[{'x_m':99,'y_m':99}],map_target_position={'x_m':99,'y_m':99},photo='/nonexistent/old-photo',previous_trial='/nonexistent/old-run')
  self.assertEqual(environment_only(poisoned),self.environment)
  snapshot={'robot_pose':[1.25,1.25,0]}
  self.assertEqual(prepare(poisoned,snapshot),prepare(self.environment,snapshot))
 def test_current_pose_not_saved_parking_pose(self):
  env=dict(self.environment,last_pose=[99,99,3])
  a=prepare(env,{'robot_pose':[1.25,1.25,0]})
  b=prepare(env,{'robot_pose':[3.25,3.25,1]})
  self.assertEqual(a['start_pose'],[1.25,1.25,0]);self.assertEqual(b['start_pose'],[3.25,3.25,1])
  self.assertNotEqual(a['stations'][0],b['stations'][0])
 def test_old_candidate_and_resume_plans_rejected(self):
  for p in ({'mode':'static_search_preview','map_prefix':self.environment['map_prefix'],'stations':[{}]}, {'previous_trial':'search_trial_02','stations':[{}]}):
   with self.assertRaises(ValueError):environment_only(p)
 def test_bad_bounds_rejected(self):
  for bounds in ([5,0,0,5],[0,float('nan'),0,5]):
   with self.assertRaises(ValueError):environment_only(dict(self.environment,rectangle=bounds))
if __name__=='__main__':unittest.main()
