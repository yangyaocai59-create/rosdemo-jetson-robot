import unittest,tempfile,json,hashlib,sys
from pathlib import Path
import yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from prepare_environment import prepare,verify
from mapping_adapter import owns_state,outcome
class Environment(unittest.TestCase):
 def fixture(self,root):
  prefix=root/'map'
  (root/'map.pgm').write_bytes(b'P5\n20 20\n255\n'+bytes([254])*400)
  (root/'map.yaml').write_text(yaml.safe_dump(dict(image='map.pgm',resolution=.1,origin=[-1.,-1.,0.],negate=0,occupied_thresh=.65,free_thresh=.196)))
  for ext in ('.posegraph','.data'):Path(str(prefix)+ext).write_bytes(b'fixture')
  (root/'mapper.yaml').write_text(yaml.safe_dump({'slam_toolbox':{'ros__parameters':dict(map_frame='map',odom_frame='odom',base_frame='base_footprint',scan_topic='/scan',use_sim_time=False)}}))
  return dict(map_prefix=str(prefix),files={ext:{'sha256':hashlib.sha256(Path(str(prefix)+ext).read_bytes()).hexdigest()} for ext in ('.yaml','.pgm','.posegraph','.data')},session_directory=str(root),start_pose=[0.,0.,0.],mode='room',last_target=[99,99],visited_viewpoints=[99])
 def test_room_new_map_no_target_history(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(Path(d));env,config,home=prepare(s,[.1,.2,.3])
   self.assertEqual(env['rectangle'],[-1,1,-1,1]);self.assertNotIn('last_target',env);self.assertNotIn('visited_viewpoints',env)
   self.assertEqual(home['pose'],[0,0,0]);self.assertEqual(config['slam_toolbox']['ros__parameters']['map_start_pose'],[.1,.2,.3])
 def test_changed_or_missing_map_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(Path(d));(Path(d)/'map.data').write_text('changed')
   with self.assertRaises(ValueError):verify(s)
 def test_rectangle_keeps_limits_and_rejects_rotation(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(Path(d));s.update(mode='rectangle',rectangle=[0,6,-9,1]);self.assertEqual(prepare(s,[0,0,0])[0]['rectangle'],[0,6,-9,1])
   s['start_pose'][2]=.2
   with self.assertRaises(ValueError):prepare(s,[0,0,0])
 def test_cancel_cannot_target_other_mapper(self):
  self.assertFalse(owns_state([{'session_directory':'/other'}],Path('/own')))
  self.assertTrue(owns_state([{'session_directory':'/own'}],Path('/own')))
 def test_map_bounds_are_not_measured_home_frame(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(Path(d));s.update(mode='rectangle',rectangle=[0,6,-9,1],start_pose=[-.001,-.003,-.065],config={'rectangle_anchor':'start_corner'})
   pose=[-.055,-.063,-.031]
   env,config,home=prepare(s,pose)
   self.assertEqual(env['start_pose'],[0,0,0]);self.assertEqual(env['rectangle'],[0,6,-9,1])
   self.assertEqual(home['pose'],s['start_pose']);self.assertEqual(config['slam_toolbox']['ros__parameters']['map_start_pose'],pose)
 def test_returned_pose_inside_inherited_boundary_allowance(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(Path(d));s.update(mode='rectangle',rectangle=[0,6,-9,1],config=dict(rectangle_anchor='start_corner',boundary_overrun_m=1.,robot_radius_m=.225,boundary_margin_m=.1,planning_boundary_buffer_m=.5,safety_extent_m=50.))
   env,_,_=prepare(s,[-.062,-.061,0.])
   for actual,expected in zip(env['rectangle'],[-.175,6.175,-9.175,1.175]):self.assertAlmostEqual(actual,expected)
   self.assertEqual(env['source_rectangle'],[0,6,-9,1])
 def test_cleanup_error_never_success(self):
  self.assertEqual(outcome(dict(stopped_verified=True,saved=True,returned=True,mapping_complete=True,error='child still alive'))['code'],'failed')
