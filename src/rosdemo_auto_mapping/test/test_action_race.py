"""An immediately completed action future must not cancel a valid new goal."""
from pathlib import Path
from types import SimpleNamespace,MethodType
import sys
import time
import numpy as np,yaml
from geometry_msgs.msg import PoseStamped
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.node import RoomMapper
from rosdemo_auto_mapping.core import Grid,ReachedViewpoints,RetryBook

class Immediate:
 def __init__(self,value):self.value=value
 def done(self):return True
 def result(self):return self.value
 def add_done_callback(self,callback):callback(self)

class Handle:
 accepted=True
 def __init__(self):self.cancelled=False
 def cancel_goal_async(self):self.cancelled=True


def test_intermediate_leg_success_remembers_actual_view_not_distant_frontier():
    actual={'x':3.,'y':0.,'yaw':0.,'frontier_x':8.5,'frontier_y':0.}
    final={**actual,'x':8.}
    n=SimpleNamespace(pending=('nav_result',Immediate(SimpleNamespace(status=4)),1e99),
        goal_role='exploration',goal=final,navigation_target=actual,
        reached=ReachedViewpoints(),retry=RetryBook(15,3),
        event=lambda *a,**k:None,c={'plan_period_s':1.},
        stop=lambda *a: (_ for _ in ()).throw(AssertionError(a)))
    RoomMapper.pending_tick(n)
    assert n.phase=='EXPLORING'
    assert not n.reached.available(actual) and n.reached.available(final)

def test_immediate_acceptance_uses_new_phase_and_old_epoch_is_cancelled():
 c=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/room.yaml').read_text());h=Handle();poses=[]
 for x in [2.,3.]:
  p=PoseStamped();p.pose.position.x=x;p.pose.position.y=2.;p.pose.orientation.w=1.;poses.append(p)
 result=SimpleNamespace(status=4,result=SimpleNamespace(path=SimpleNamespace(poses=poses)))
 def fail(*args):raise AssertionError(args)
 n=SimpleNamespace(pending=('plan_result',Immediate(result),1e99),phase='RETURN_PLANNING',goal_role='return',goal={'x':3.,'y':2.,'yaw':0.},map=Grid(np.zeros((120,120),dtype=np.int16),.05,(0.,0.)),c=c,corner_entry_active=False,action_epoch=0,navigator=SimpleNamespace(send_goal_async=lambda q:Immediate(h)),pose_msg=lambda g:PoseStamped(),event=lambda *a,**k:None,stop=fail)
 n.late_goal_guard=MethodType(RoomMapper.late_goal_guard,n);RoomMapper.pending_tick(n)
 assert n.phase=='RETURNING' and not h.cancelled
 n.action_epoch+=1;n.late_goal_guard(Immediate(h),n.action_epoch-1);assert h.cancelled

def test_verified_corner_staging_advances_before_home_can_complete():
 events=[];stops=[];now=time.monotonic()
 n=SimpleNamespace(phase='RETURN_VERIFY',return_targets=[[.4875,-.4875,2.356],[0.,0.,0.]],return_leg=0,pose=[.4875,-.4875,2.356],c={'return_xy_tolerance_m':.15,'return_yaw_tolerance_rad':.2},stopped=lambda:True,event=lambda *a,**k:events.append((a,k)),stop=lambda *a:stops.append(a),mapping_complete=True,start_pose=[0.,0.,0.],return_attempts=2)
 RoomMapper.return_tick(n,now)
 assert n.return_leg==1 and n.phase=='RETURN_PLANNING' and n.return_attempts==0 and not stops
 n.phase='RETURN_VERIFY';n.pose=[0.,0.,0.];RoomMapper.return_tick(n,now+1)
 assert n.return_state=='SUCCEEDED' and stops==[('returned_to_start','DONE')]

def test_missing_goal_acceptance_is_not_assumed_rejected():
 stops=[]
 n=SimpleNamespace(pending=('nav_send',Immediate(None),1e99),nav_submission_uncertain=False,
                   stop=lambda *a:stops.append(a))
 RoomMapper.pending_tick(n)
 assert n.nav_submission_uncertain and 'acceptance response missing' in stops[0][0]

def test_nonterminal_navigation_result_keeps_handle_for_cleanup():
 stops=[];handle=Handle()
 n=SimpleNamespace(pending=('nav_result',Immediate(SimpleNamespace(status=2)),1e99),
                   goal_handle=handle,stop=lambda *a:stops.append(a))
 RoomMapper.pending_tick(n)
 assert n.goal_handle is handle and 'result not terminal' in stops[0][0]
