import ast,sys,time,unittest
from pathlib import Path
from types import SimpleNamespace as S
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import bottle_candidate,repeated_bottle,latest_frame
from nav_cancel_identity import cancellation_acknowledged,navigation_terminal

class CandidateStop(unittest.TestCase):
 def test_actual_stop_wait_requires_new_continuous_feedback(self):
  from search_cleanup import wheel_stop_evidence
  tree=ast.parse(Path(__file__).resolve().parents[1].joinpath('run_object_search.py').read_text())
  fn=next(node for node in ast.walk(tree) if isinstance(node,ast.FunctionDef) and node.name=='stopped')
  module=ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[]))
  clock=[10.0];rows=[{'elapsed_s':9.9,'stamp':9.9,'velocity':[0,0,0,0]}]
  n=S(begin=0,rows={'/joint_states':rows})
  def spin(_):clock[0]+=0.1
  ns=dict(n=n,time=S(monotonic=lambda:clock[0]),spin=spin,wheel_stop_evidence=wheel_stop_evidence)
  exec(compile(module,'actual_stopped','exec'),ns)
  with self.assertRaisesRegex(RuntimeError,'not verified'):ns['stopped']()
  clock[0]=20.0;rows.clear()
  def spin_with_feedback(_):
   clock[0]+=0.1;rows.append({'elapsed_s':clock[0],'stamp':clock[0],'velocity':[0,0,0,0]})
  ns['spin']=spin_with_feedback
  ns['stopped']()
  self.assertGreaterEqual(len(rows),6)

 def message(self):
  return {'status':'ok','stamp_ns':10_000_000_000,'objects':[{'label':'bottle','confidence':.01,'depth_z_m':None,'box_xyxy':[0,100,30,180]}]}
 def test_weak_edge_without_depth_can_stop_but_not_confirm(self):
  m=self.message()
  self.assertIsNotNone(bottle_candidate(m,m['stamp_ns']))
  self.assertFalse(repeated_bottle([m],m['stamp_ns']))
 def test_stale_future_other_class_and_bad_box(self):
  m=self.message()
  for now in (m['stamp_ns']-1,m['stamp_ns']+1_000_000_001):self.assertIsNone(bottle_candidate(m,now))
  m['objects'][0]['label']='chair';self.assertIsNone(bottle_candidate(m,m['stamp_ns']))
  m=self.message();m['objects'][0]['box_xyxy'][2]=float('nan');self.assertIsNone(bottle_candidate(m,m['stamp_ns']))
 def test_actual_go_cancels_and_checks_stop_before_observation(self):
  # Execute the real nested go function with mocked ROS action transport.
  tree=ast.parse(Path(__file__).resolve().parents[1].joinpath('run_object_search.py').read_text())
  fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='go')
  fn.body[0]=ast.Global(names=fn.body[0].names)
  module=ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[]))
  events=[];terminal=S(status=5)
  future=S(done=lambda:False)
  goal_id=S(uuid=list(range(16)))
  handle=S(accepted=True,goal_id=goal_id,get_result_async=lambda:future,cancel_goal_async=lambda:events.append('cancel') or 'cancel')
  acceptance=S(done=lambda:True,result=lambda:handle)
  def wait(f,t):
   if f is acceptance:return f.result()
   if f=='cancel':return S(return_code=0,goals_canceling=[S(goal_id=goal_id)])
   events.append('terminal');return terminal
  def goal():return S(pose=S(header=S(),pose=S(position=S(),orientation=S())))
  ns=dict(pending_goal_future=None,submission_uncertain=False,navigation_failure=None,navigation_terminal=navigation_terminal,label='瓶子',visual_mode=False,search_policy={'candidate_cooldown_s':15},stage=lambda *a:None,phase="search",handle=None,candidate_pause_until=0,guard=lambda:None,check_localization_session=lambda **kw:None,spin=lambda _:None,wait=wait,time=time,
          math=__import__('math'),NavigateToPose=S(Goal=goal),nav=S(send_goal_async=lambda g:acceptance),
          n=S(record=lambda *a:None,get_clock=lambda:S(now=lambda:S(nanoseconds=10_000_000_000,to_msg=lambda:None))),
          observations=[self.message()],bottle_candidate=bottle_candidate,latest_frame=latest_frame,cancellation_acknowledged=cancellation_acknowledged,skills=S(stop_and_verify=lambda:events.append('stopped')))
  exec(compile(module,'actual_go','exec'),ns)
  self.assertFalse(ns['go']([0,0,0],watch_candidates=True))
  self.assertEqual(events,['cancel','terminal','stopped'])
  self.assertIsNone(ns['handle'])
 def test_actual_go_records_raw_terminal_failure(self):
  from framework.errors import TaskError
  tree=ast.parse(Path(__file__).resolve().parents[1].joinpath('run_object_search.py').read_text())
  fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='go')
  fn.body[0]=ast.Global(names=fn.body[0].names)
  module=ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[]))
  future=S(done=lambda:True,result=lambda:S(status=5))
  handle=S(accepted=True,get_result_async=lambda:future)
  def goal():return S(pose=S(header=S(),pose=S(position=S(),orientation=S())))
  ns=dict(pending_goal_future=None,submission_uncertain=False,navigation_terminal=navigation_terminal,handle=None,candidate_pause_until=0,navigation_failure=None,phase='return',
          guard=lambda:None,check_localization_session=lambda **kw:None,stage=lambda *a:None,time=time,math=__import__('math'),
          NavigateToPose=S(Goal=goal),nav=S(send_goal_async=lambda _:S(done=lambda:True,result=lambda:handle)),wait=lambda f,t:f.result(),
          n=S(record=lambda *a:None,get_clock=lambda:S(now=lambda:S(to_msg=lambda:None))),TaskError=TaskError)
  exec(compile(module,'actual_go','exec'),ns)
  with self.assertRaises(TaskError):ns['go']([0,0,0])
  self.assertEqual(ns['navigation_failure']['status'],5)
  self.assertEqual(ns['navigation_failure']['phase'],'return')
if __name__=='__main__':unittest.main()
