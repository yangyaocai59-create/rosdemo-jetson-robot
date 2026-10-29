#!/usr/bin/env python3
"""Read-only live Nav2 path check for first search station and return."""
import argparse,json,math,time
from pathlib import Path
import rclpy
from rclpy.action import ActionClient
from rclpy.time import Time
from nav2_msgs.action import ComputePathToPose
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from rclpy.qos import qos_profile_sensor_data,QoSProfile,DurabilityPolicy
from tf2_ros import Buffer,TransformListener

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('preview',type=Path);p.add_argument('output',type=Path);p.add_argument('--paused-supervised-stack',action='store_true');args=p.parse_args()
 plan=json.loads(args.preview.read_text());rclpy.init();n=rclpy.create_node('object_search_path_check');b=Buffer();listener=TransformListener(b,n);wheels=[]
 sub=n.create_subscription(JointState,'/joint_states',lambda m:wheels.append((time.monotonic(),list(m.velocity))),qos_profile_sensor_data)
 state=[]
 state_sub=n.create_subscription(String,'/exploration/state',lambda m:state.append((time.monotonic(),json.loads(m.data))),QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
 client=ActionClient(n,ComputePathToPose,'/compute_path_to_pose');handle=None
 def check():
  pubs=sorted(p.node_name for p in n.get_publishers_info_by_topic('/cmd_vel'))
  if args.paused_supervised_stack:
   if pubs!=['scan_cmd_vel_guard'] or not state or time.monotonic()-state[-1][0]>1.6 or state[-1][1].get('enabled') or not state[-1][1].get('external_navigation') or state[-1][1].get('ready_error'):raise RuntimeError('Expected healthy paused supervised stack')
  elif pubs:raise RuntimeError('Unexpected chassis command publisher')
  if n.get_publishers_info_by_topic('/relocalization/cmd_vel_disabled'):raise RuntimeError('Unexpected isolated chassis command publisher')
  if not wheels or time.monotonic()-wheels[-1][0]>.6 or len(wheels[-1][1])!=4 or any(abs(v)>1e-6 for v in wheels[-1][1]):raise RuntimeError('Stationary fresh wheel feedback required')
 def wait(f,seconds):
  until=time.monotonic()+seconds
  while not f.done() and time.monotonic()<until:rclpy.spin_once(n,timeout_sec=.05);check()
  if not f.done():raise RuntimeError('Planner response timeout')
  return f.result()
 def setpose(p,xyyaw):
  p.header.frame_id='map';p.header.stamp=n.get_clock().now().to_msg();p.pose.position.x,p.pose.position.y=map(float,xyyaw[:2]);p.pose.orientation.z=math.sin(xyyaw[2]/2);p.pose.orientation.w=math.cos(xyyaw[2]/2)
 result={'motion_enabled':False,'navigate_action_sent':False,'paths':[]}
 try:
  until=time.monotonic()+12
  while time.monotonic()<until:
   rclpy.spin_once(n,timeout_sec=.05)
   if len(wheels)>=10 and (state or not args.paused_supervised_stack) and b.can_transform('map','base_footprint',Time()):break
  check();assert client.wait_for_server(timeout_sec=8),'Planner unavailable'
  t=b.lookup_transform('map','base_footprint',Time());q=t.transform.rotation
  start=[t.transform.translation.x,t.transform.translation.y,math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))]
  assert math.dist(start[:2],plan['start_pose'][:2])<.15,'Robot moved since preview'
  station=plan['stations'][0];target=[station['x_m'],station['y_m'],0.]
  for name,a,z in [('outbound',start,target),('return',target,start)]:
   goal=ComputePathToPose.Goal();goal.planner_id='GridBased';goal.use_start=True;setpose(goal.start,a);setpose(goal.goal,z)
   handle=wait(client.send_goal_async(goal),5);assert handle.accepted,'Planner rejected'
   response=wait(handle.get_result_async(),15);handle=None
   path=response.result.path;points=[[v.pose.position.x,v.pose.position.y] for v in path.poses]
   assert response.status==4 and path.header.frame_id=='map' and points,'No map path'
   assert math.dist(points[-1],z[:2])<.15,'Planner endpoint differs'
   result['paths'].append({'leg':name,'start':a,'goal':z,'length_m':sum(math.dist(a,b) for a,b in zip(points,points[1:])),'points':points,'status':response.status})
  result['status']='first_station_paths_available';check()
 except Exception as exc:result['status']='blocked';result['error']=str(exc)
 finally:
  if handle:
   f=handle.cancel_goal_async();rclpy.spin_until_future_complete(n,f,timeout_sec=2)
  args.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='paths'},indent=2))
  client.destroy();n.destroy_node();rclpy.shutdown()
 if result['status']=='blocked':raise SystemExit(1)
if __name__=='__main__':main()
