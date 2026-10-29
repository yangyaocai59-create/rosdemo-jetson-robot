#!/usr/bin/python3
"""Explicit finite waypoint run under an independent bounds/heartbeat supervisor."""
import argparse,itertools,json,math,signal,time
from pathlib import Path
import rclpy
from rclpy.action import ActionClient
from rclpy.time import Time
from nav2_msgs.action import NavigateToPose
from std_msgs.msg import Bool
from tf2_ros import Buffer,TransformListener
from exploration_monitor import Monitor

class Finished(Exception):pass

def heartbeat_supervisor_count(node):
 return sum(p.node_name=='exploration_session' and p.node_namespace=='/'
            for p in node.get_subscriptions_info_by_topic('/central_patrol/heartbeat'))

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('route',type=Path);parser.add_argument('output',type=Path);parser.add_argument('--allow-motion',action='store_true');args=parser.parse_args()
 if not args.allow_motion:parser.error('Real goals require explicit --allow-motion')
 route=json.loads(args.route.read_text());limit=float(route['max_run_s']);assert 1<=limit<=300
 goal_cap=route.get('max_goals');assert goal_cap is None or (type(goal_cap) is int and 1<=goal_cap<=1000),'max_goals must be a positive integer'
 assert route['frame']=='map' and route['cycle'] and len(route['bounds'])==4
 for p in [route['entry']]+route['cycle']:
  assert len(p)==3 and all(math.isfinite(v) for v in p)
  assert route['bounds'][0]<=p[0]<=route['bounds'][1] and route['bounds'][2]<=p[1]<=route['bounds'][3]
 args.output.mkdir(parents=True,exist_ok=True);assert not (args.output/'trial.jsonl').exists(),'Refusing to overwrite a run'
 rclpy.init(args=[]);n=Monitor(args.output/'trial.jsonl');buf=Buffer();listener=TransformListener(buf,n)
 hb=n.create_publisher(Bool,'/central_patrol/heartbeat',10);timer=n.create_timer(.1,lambda:hb.publish(Bool(data=True)))
 nav=ActionClient(n,NavigateToPose,'/navigate_to_pose');started=None;handle=None;attempted=False;goals=[];stop_reason=None;error=None;state_at_stop=None
 def guard():
  if started is None:return
  if time.monotonic()-started>limit+3:raise RuntimeError('Supervisor did not stop before secondary deadline')
  latest=n.rows.get('/exploration/state',[])
  if not latest or time.time()-latest[-1]['receive_wall_s']>1.6:raise RuntimeError('Supervisor state stale')
  if not n.state.get('enabled'):
   if 'time limit' in n.state.get('reason',''):raise Finished(n.state['reason'])
   raise RuntimeError('Supervisor paused: '+str(n.state))
 def wait(future,seconds):
  deadline=time.monotonic()+seconds
  while not future.done():
   rclpy.spin_once(n,timeout_sec=.03);guard()
   if time.monotonic()>deadline:raise RuntimeError('Navigation action response timed out')
  return future.result()
 def interrupt(sig,frame):raise KeyboardInterrupt
 signal.signal(signal.SIGTERM,interrupt)
 try:
  assert nav.wait_for_server(timeout_sec=8),'Nav2 action not ready'
  end=time.monotonic()+12
  while time.monotonic()<end:
   n.spin_for(.1)
   joints=n.rows.get('/joint_states',[])
   if n.state and n.state.get('external_navigation') and not n.state.get('ready_error') and joints and time.time()-joints[-1]['receive_wall_s']<.5:break
  assert n.state.get('external_navigation') and n.state['motion_output'] and not n.state['enabled'],n.state
  assert n.state['patrol_bounds']==route['bounds'] and n.state['max_run_s']==limit
  assert n.summary()['publishers']['/cmd_vel']==['scan_cmd_vel_guard']
  joints=n.rows.get('/joint_states',[])
  assert joints and time.time()-joints[-1]['receive_wall_s']<.5,'Fresh joint feedback not received before start'
  assert len(joints[-1]['velocity'])==4 and all(abs(v)<1e-9 for v in joints[-1]['velocity']),'Four stationary wheels must be confirmed before start'
  assert heartbeat_supervisor_count(n)==1,'Expected one independent heartbeat supervisor'
  assert not set(n.get_node_names()) & {'explore_node'},'Frontier explorer must be absent'
  n.spin_for(.3);attempted=True;n.set_enabled(True)
  end=time.monotonic()+1.8
  while time.monotonic()<end and not n.state['enabled']:n.spin_for(.03)
  assert n.state['enabled'],n.state;started=time.monotonic()-n.state['elapsed_s']
  targets=itertools.chain([route['entry']],itertools.cycle(route['cycle']))
  for index,p in enumerate(targets):
   guard()
   # Do not start another leg in the final three seconds; the independent
   # supervisor still runs its full deadline while the vehicle holds stopped.
   if time.monotonic()-started>=limit-3:
    while True:rclpy.spin_once(n,timeout_sec=.03);guard()
   goal=NavigateToPose.Goal();goal.pose.header.frame_id='map';goal.pose.header.stamp=n.get_clock().now().to_msg();goal.pose.pose.position.x,goal.pose.pose.position.y=p[:2];goal.pose.pose.orientation.z,goal.pose.pose.orientation.w=math.sin(p[2]/2),math.cos(p[2]/2)
   item={'index':index,'goal':p,'requested_wall_s':time.time(),'requested_elapsed_s':time.monotonic()-started};goals.append(item);n.record('waypoint_request',item)
   handle=wait(nav.send_goal_async(goal),5);assert handle and handle.accepted,'Navigation rejected waypoint'
   result=wait(handle.get_result_async(),75);item['status']=result.status if result else None;item['completed_wall_s']=time.time()
   if result and result.status==5 and time.monotonic()-started>=limit-1:
    # Goal cancellation can arrive before the supervisor's 1 Hz state update.
    end=time.monotonic()+1.5
    while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.03);guard()
   assert result and result.status==4,'Waypoint action did not succeed: '+str(item)
   t=buf.lookup_transform('map','base_footprint',Time());v=t.transform.translation;q=t.transform.rotation;item['estimated_arrival']=[v.x,v.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))];item['estimated_position_error_m']=math.hypot(v.x-p[0],v.y-p[1]);n.record('waypoint_result',item);handle=None
   if goal_cap is not None and index+1>=goal_cap:
    stop_reason='Requested waypoint sequence completed';break
 except Finished as exc:stop_reason=str(exc)
 except KeyboardInterrupt:stop_reason='Interrupted by operator'
 except Exception as exc:error=repr(exc);stop_reason='Run stopped on error'
 finally:
  state_at_stop=dict(n.state)
  if attempted:
   try:n.set_enabled(False)
   except Exception as exc:n.record('cleanup_error',{'error':repr(exc)})
  if handle:
   try:
    f=handle.cancel_goal_async();rclpy.spin_until_future_complete(n,f,timeout_sec=2)
   except Exception as exc:n.record('cleanup_error',{'error':repr(exc)})
  n.spin_for(3);timer.cancel();hb.publish(Bool(data=False))
  summary=n.summary();summary.update(stop_reason=stop_reason,error=error,state_at_stop=state_at_stop,waypoints=goals,route=route,elapsed_s=time.monotonic()-started if started else None,final_joint_velocity=n.rows['/joint_states'][-1]['velocity'] if n.rows.get('/joint_states') else None,velocity_publisher_created=False)
  (args.output/'trial.json').write_text(json.dumps(summary,indent=2));print(json.dumps({k:v for k,v in summary.items() if k in ('stop_reason','error','state_at_stop','elapsed_s','final_joint_velocity','waypoints')},indent=2),flush=True)
  n.file.close();nav.destroy();n.destroy_node();rclpy.try_shutdown()
 if error:raise RuntimeError(error)

if __name__=='__main__':main()
