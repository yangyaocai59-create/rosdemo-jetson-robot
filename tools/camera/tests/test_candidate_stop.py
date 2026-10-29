import ast,sys,time,unittest
from pathlib import Path
from types import SimpleNamespace as S
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_policy import bottle_candidate,repeated_bottle

class CandidateStop(unittest.TestCase):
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
  handle=S(accepted=True,get_result_async=lambda:future,cancel_goal_async=lambda:events.append('cancel') or 'cancel')
  def wait(f,t):
   if f=='send':return handle
   if f=='cancel':return S(return_code=0,goals_canceling=[1])
   events.append('terminal');return terminal
  def goal():return S(pose=S(header=S(),pose=S(position=S(),orientation=S())))
  ns=dict(stage=lambda *a:None,phase="search",handle=None,candidate_pause_until=0,guard=lambda:None,spin=lambda _:None,wait=wait,time=time,
          math=__import__('math'),NavigateToPose=S(Goal=goal),nav=S(send_goal_async=lambda g:'send'),
          n=S(record=lambda *a:None,get_clock=lambda:S(now=lambda:S(nanoseconds=10_000_000_000,to_msg=lambda:None))),
          observations=[self.message()],bottle_candidate=bottle_candidate,stopped=lambda:events.append('stopped'))
  exec(compile(module,'actual_go','exec'),ns)
  self.assertFalse(ns['go']([0,0,0],watch_candidates=True))
  self.assertEqual(events,['cancel','terminal','stopped'])
  self.assertIsNone(ns['handle'])
if __name__=='__main__':unittest.main()
