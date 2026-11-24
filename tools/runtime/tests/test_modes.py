import sys,tempfile,unittest,signal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from runtime.manager import Runtime, watched_name

def test_process_discovery_includes_shells_and_ros_launch_before_nodes_exist():
 assert watched_name(['bash', '/workspace/tools/object_search.sh', 'stack']) == 'object_search.sh'
 assert watched_name(['bash', '/workspace/tools/camera/start_object_vision.sh', 'all']) == 'start_object_vision.sh'
 assert watched_name(['/usr/bin/python3', '/opt/ros/humble/bin/ros2', 'launch',
                      'rosdemo_exploration', 'bringup.launch.py', 'slam_mode:=localization']) == 'rosdemo_exploration/bringup.launch.py'
 assert watched_name(['/usr/bin/python3', '/opt/ros/humble/bin/ros2', 'launch',
                      'unrelated_package', 'bringup.launch.py']) is None
 assert watched_name(['bash', '-c', 'echo object_search.sh']) is None
 assert watched_name(['echo', '/workspace/tools/object_search.sh']) is None
 assert watched_name(['python3', '/tmp/unrelated.py', '/workspace/tools/object_search.sh']) is None
 assert watched_name(['echo', 'ros2', 'launch', 'rosdemo_exploration', 'bringup.launch.py']) is None
 assert watched_name(['python3.10', '/workspace/tools/camera/detect.py']) == 'detect.py'
class Process:
 def __init__(self,pid):self.pid=pid;self.code=None
 def poll(self):return self.code
class Modes(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.calls=[];self.signals=[];self.procs={};self.external=[];self.ready=True
  def spawn(command,**kw):
   p=Process(100+len(self.procs));self.procs[p.pid]=p;self.calls.append(command);return p
  def kill(pid,sig):self.signals.append((pid,sig));self.procs[pid].code=0
  self.r=Runtime(self.tmp.name,'object_search.sh',lambda _:dict(ready=self.ready,issues=['not stopped']),spawn,lambda:self.external,kill,lambda pid:self.procs[pid].code is None)
  self.addCleanup(lambda:[v['log'].close() for v in self.r.children.values()])
 def test_readonly_startup(self):
  self.assertEqual(self.r.status()['mode'],'standby');self.assertEqual(self.calls,[])
 def test_search_only_prepares_no_goal(self):
  self.r.switch('search');self.assertEqual([x[-1] for x in self.calls],['stack','vision']);self.assertFalse(self.r.status()['motion_submitted'])
 def test_repeat_has_no_duplicate(self):
  self.r.switch('search');self.r.switch('search');self.assertEqual(len(self.calls),2)
 def test_mapping_releases_owned_vision_and_stack(self):
  self.r.switch('search');self.r.switch('mapping');self.assertEqual(len(self.signals),2);self.assertEqual(self.r.children,{})
  self.assertEqual(len(self.calls),2)
 def test_unverified_stop_blocks_transition(self):
  self.r.switch('search');self.ready=False
  with self.assertRaises(RuntimeError):self.r.switch('mapping')
  self.assertEqual(self.signals,[]);self.assertEqual(self.r.mode,'search')
 def test_external_never_killed_or_adopted(self):
  self.external=[{'pid':4,'group':4,'name':'rosdemo_base_driver'}]
  with self.assertRaises(RuntimeError):self.r.switch('search')
  self.assertFalse(self.calls);self.assertFalse(self.signals)
 def test_camera_shutdown_keeps_stack(self):
  self.r.switch('search');stack=self.r.children['stack']['process'].pid;self.r.switch('localization')
  self.assertEqual(list(self.r.children),['stack']);self.assertTrue(all(p!=stack for p,_ in self.signals))
 def test_exited_child_shown_degraded(self):
  self.r.switch('search');self.r.children['vision']['process'].code=1
  self.assertEqual(self.r.status()['state'],'degraded')
 def test_maintenance_stops_owned_services_without_launch(self):
  self.r.switch('search');count=len(self.calls);self.r.switch('maintenance')
  self.assertEqual(len(self.calls),count);self.assertEqual(self.r.children,{});self.assertEqual(self.r.mode,'maintenance')
 def test_invalid_mode_no_effect(self):
  with self.assertRaises(ValueError):self.r.switch('shell')
  self.assertEqual(self.calls,[])
 def test_restart_never_uses_saved_pid(self):
  self.r.switch('search');other=Runtime(self.tmp.name,'entry',lambda _:None,spawn=lambda *a,**kw:self.fail('unexpected spawn'),scan=lambda:[])
  self.assertEqual(other.children,{})
 def test_restart_refuses_orphaned_startup_shell_without_adopting_or_signalling_it(self):
  orphan={'pid':800,'group':800,'name':watched_name(['bash','/workspace/tools/object_search.sh','stack'])}
  other=Runtime(self.tmp.name,'entry',lambda _:None,spawn=lambda *a,**kw:self.fail('unexpected spawn'),
                scan=lambda:[orphan],signal_group=lambda *a:self.fail('orphan signalled'))
  with self.assertRaisesRegex(RuntimeError,'非本管理器启动'):
   other.switch('localization')
  self.assertEqual(other.children,{})
 def fake_time(self):
  self.now=0.;self.r.clock=lambda:self.now
  self.r.sleep=lambda seconds:setattr(self,'now',self.now+seconds)
  self.r.startup_limits={'stack':1.,'vision':1.}
 def test_vision_waits_for_actual_stack_readiness(self):
  self.fake_time();checks=[]
  def probe(kind):
   checks.append(kind)
   if kind=='stack_startup':
    self.assertEqual([x[-1] for x in self.calls],['stack'])
    self.assertEqual(self.r.status()['state'],'starting')
    return {'ready':len(checks)>=3,'issues':['loading']}
   self.assertEqual(checks[:3],['stack_startup']*3)
   return {'ready':True}
  self.r.probe=probe;self.r.switch('search')
  self.assertEqual(checks,['stack_startup']*3+['vision_startup','stack_post_vision'])
 def test_search_not_ready_when_navigation_degrades_after_vision(self):
  self.fake_time();checks=[]
  def probe(kind):
   checks.append(kind)
   if kind=='stack_post_vision':
    self.now+=20
    return {'ready':False,'issues':['雷达连续性异常']}
   return {'ready':True}
  self.r.probe=probe
  with self.assertRaisesRegex(RuntimeError,'雷达连续性异常'):self.r.switch('search')
  self.assertEqual(self.r.mode,'standby')
  self.assertEqual(checks,['stack_startup','vision_startup','stack_post_vision']*1+['stack_post_vision'])
  self.assertEqual(self.signals,[])
 def test_timeout_does_not_start_vision_or_restart_stack(self):
  self.fake_time();self.r.probe=lambda _:dict(ready=False,issues=['missing TF'])
  with self.assertRaisesRegex(RuntimeError,'missing TF'):self.r.switch('search')
  self.assertEqual([x[-1] for x in self.calls],['stack']);self.assertEqual(self.signals,[])
  self.assertEqual(self.r.status()['state'],'degraded')
 def test_late_ready_is_not_accepted(self):
  self.fake_time()
  def probe(_):self.now=2.;return {'ready':True}
  self.r.probe=probe
  with self.assertRaisesRegex(RuntimeError,'超时'):self.r.switch('search')
  self.assertEqual(len(self.calls),1)
 def test_exit_during_probe_prevents_vision(self):
  def probe(_):self.r.children['stack']['process'].code=1;return {'ready':True}
  self.r.probe=probe
  with self.assertRaisesRegex(RuntimeError,'期间退出'):self.r.switch('search')
  self.assertEqual(len(self.calls),1)
 def test_fully_exited_stack_can_be_released_without_feedback(self):
  self.r.switch('localization');self.r.children['stack']['process'].code=1
  self.r.probe=lambda _:self.fail('No live stack exists to publish feedback')
  self.r.switch('standby');self.assertEqual(self.r.children,{})
 def test_orphan_group_requires_transition_check(self):
  self.r.switch('localization');self.r.children['stack']['process'].code=1
  self.r.alive=lambda _:True;self.ready=False
  with self.assertRaisesRegex(RuntimeError,'暂不能切换'):self.r.switch('standby')
  self.assertIn('stack',self.r.children);self.assertEqual(self.signals,[])
 def test_exited_leader_with_live_group_is_not_signalled_or_replaced(self):
  self.r.switch('localization');self.r.children['stack']['process'].code=1
  self.r.alive=lambda _:True
  with self.assertRaisesRegex(RuntimeError,'身份无法确认'):
   self.r.switch('standby')
  self.assertIn('stack',self.r.children);self.assertEqual(self.signals,[])
  self.assertEqual(len(self.calls),1)
 def test_group_exits_before_stop_signal(self):
  self.r.switch('localization')
  def exited(pid,sig):
   self.procs[pid].code=0
   raise ProcessLookupError()
  self.r.signal_group=exited
  self.r.switch('standby')
  self.assertEqual(self.r.children,{})
if __name__=='__main__':unittest.main()
