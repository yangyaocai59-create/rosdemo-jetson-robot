#!/usr/bin/python3
"""Domain 85 / localhost only. Real RoomMapper, synthetic inputs/action servers.

Actual map_saver_cli; graph serialization is mocked. Never /cmd_vel or hardware.
"""
import json,math,os,sys,time,threading
from pathlib import Path
import numpy as np,yaml,rclpy
from rclpy.node import Node
from rclpy.action import ActionServer,CancelResponse,GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.qos import QoSProfile,DurabilityPolicy
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.action import ComputePathToPose,NavigateToPose
from geometry_msgs.msg import PoseStamped,TransformStamped
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool,String
from std_srvs.srv import SetBool,Trigger
from slam_toolbox.srv import SerializePoseGraph
from tf2_ros import TransformBroadcaster
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.node import RoomMapper
assert os.environ['ROS_DOMAIN_ID']=='85' and os.environ['ROS_LOCALHOST_ONLY']=='1'
root=Path(os.environ['ROOM_TEST_OUTPUT']);root.mkdir(parents=True,exist_ok=True);os.environ['HOME']=str(root/'test_home');Path.home().mkdir(exist_ok=True)
rclpy.init(args=[])
class Fixture(Node):
 def __init__(self):
  super().__init__('exploration_session');self.reset();q=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)
  self.map_pub=self.create_publisher(OccupancyGrid,'/map',q);self.cost_pub=self.create_publisher(OccupancyGrid,'/global_costmap/costmap',q);self.state_pub=self.create_publisher(String,'/exploration/state',q);self.joints=self.create_publisher(JointState,'/joint_states',10);self.tf=TransformBroadcaster(self)
  self.hb=self.create_subscription(Bool,'/central_patrol/heartbeat',lambda m:None,10);self.control=self.create_service(SetBool,'/exploration/set_enabled',self.enable);self.serializer=self.create_service(SerializePoseGraph,'/slam_toolbox/serialize_map',self.serialize)
  group=ReentrantCallbackGroup();self.planner=ActionServer(self,ComputePathToPose,'/compute_path_to_pose',self.compute,callback_group=group);self.navigator=ActionServer(self,NavigateToPose,'/navigate_to_pose',self.navigate,goal_callback=self.accept,cancel_callback=self.cancel,callback_group=group);self.timer=self.create_timer(.05,self.feed)
 def reset(self):
  self.x=2.;self.y=2.;self.yaw=0.;self.error='';self.enabled=False;self.closed=False;self.unknown=False;self.all_costs_blocked=False;self.keep_open=False;self.home_mode='success';self.hold=True;self.hold_all=False;self.accept_delay=0.;self.targets=[];self.cancelled=0;self.enable_count=0;self.serialize_count=0
 def enable(self,q,r):
  self.enabled=q.data;self.enable_count+=int(q.data);r.success=True;return r
 def serialize(self,q,r):
  self.serialize_count+=1;Path(q.filename+'.posegraph').write_bytes(b'FIXTURE ONLY');Path(q.filename+'.data').write_bytes(b'FIXTURE ONLY');r.result=0;return r
 def compute(self,h):
  r=ComputePathToPose.Result();r.path.header.frame_id='map';target=h.request.goal.pose.position
  for a in np.linspace(0.,1.,30):
   p=PoseStamped();p.header.frame_id='map';p.pose.position.x=self.x+float(a)*(target.x-self.x);p.pose.position.y=self.y+float(a)*(target.y-self.y);p.pose.orientation.w=1.;r.path.poses.append(p)
  h.succeed();return r
 def cancel(self,q):self.cancelled+=1;return CancelResponse.ACCEPT
 def accept(self,q):time.sleep(self.accept_delay);return GoalResponse.ACCEPT
 def navigate(self,h):
  p=h.request.pose.pose;home=math.hypot(p.position.x-2.,p.position.y-2.)<.01;self.targets.append({'x':p.position.x,'y':p.position.y,'home':home,'time':time.monotonic()})
  if home and self.home_mode=='reject':h.abort();return NavigateToPose.Result()
  if self.hold_all or (home and self.home_mode=='hold'):
   while self.hold and not h.is_cancel_requested:time.sleep(.02)
   if h.is_cancel_requested:h.canceled()
   else:h.abort()
   return NavigateToPose.Result()
  self.x=p.position.x;self.y=p.position.y;self.yaw=math.atan2(2*p.orientation.w*p.orientation.z,1-2*p.orientation.z*p.orientation.z)
  if home and self.home_mode=='bad_heading':self.yaw=.6
  if not self.keep_open:self.closed=True
  h.succeed();return NavigateToPose.Result()
 def feed(self):
  stamp=self.get_clock().now().to_msg();a=np.full((100,120),-1,dtype=np.int16);a[10:90,10:90]=0;a[10:90,10]=100;a[10,10:90]=100;a[89,10:90]=100
  if self.closed:a[10:90,89]=100
  if self.unknown:a[:]=-1
  m=OccupancyGrid();m.header.frame_id='map';m.header.stamp=stamp;m.info.resolution=.05;m.info.width=120;m.info.height=100;m.info.origin.orientation.w=1.;m.data=a.ravel().astype(np.int8).tolist();self.map_pub.publish(m)
  if self.all_costs_blocked:m.data=[100]*len(m.data)
  self.cost_pub.publish(m)
  t=TransformStamped();t.header.frame_id='map';t.child_frame_id='base_footprint';t.header.stamp=stamp;t.transform.translation.x=self.x;t.transform.translation.y=self.y;t.transform.rotation.z=math.sin(self.yaw/2);t.transform.rotation.w=math.cos(self.yaw/2);self.tf.sendTransform(t)
  j=JointState();j.header.stamp=stamp;j.velocity=[0.]*4;self.joints.publish(j);self.state_pub.publish(String(data=json.dumps({'enabled':self.enabled,'ready_error':self.error,'reason':'fixture','external_navigation':True})))
f=Fixture();ex=MultiThreadedExecutor(num_threads=5);ex.add_node(f);thread=threading.Thread(target=ex.spin,daemon=True);thread.start();node=None;results={}
base=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/room.yaml').read_text());base.update(max_duration_s=30.,completion_stable_s=5.,plan_period_s=1.,return_timeout_s=20.,return_retry_delay_s=.2,return_max_attempts=2,startup_timeout_s=10.,startup_motion_timeout_s=10.)
def wait(predicate,timeout=20):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if predicate():return
  time.sleep(.04)
 raise AssertionError('Timeout: '+str(node.phase)+' / '+str(node.reason))
def close():
 global node
 if node is None:return
 f.hold=False;time.sleep(.15);ex.remove_node(node);node.planner.destroy();node.navigator.destroy();node.listener.unregister();node.pool.shutdown(wait=True);node.log.close();node.destroy_node();node=None;time.sleep(1.5)
def new(name,autostart=True,session=None):
 global node
 close();f.reset();folder=root/name;folder.mkdir();(folder/'room.yaml').write_text(yaml.safe_dump(base));(folder/'session.json').write_text(json.dumps({'autostart':autostart,**(session or {})}));node=RoomMapper(folder);ex.add_node(node);wait(lambda:node.map is not None and node.supervisor and node.pose is not None);wait(lambda:node.get_node_names().count('room_mapper')==1);return folder
def terminal(timeout=30):
 wait(lambda:node.phase in ('DONE','PARTIAL','FAULT') and (node.folder/'result.json').exists(),timeout)
 assert not node.get_publishers_info_by_topic('/cmd_vel');return json.loads((node.folder/'result.json').read_text())
def service(name):
 client=f.create_client(Trigger,'/auto_mapping/'+name);assert client.wait_for_service(timeout_sec=3);future=client.call_async(Trigger.Request());wait(lambda:future.done(),5);assert future.result().success,future.result().message
try:
 # Automatic inputs-ready start -> early completion -> checked home return.
 new('autostart_home');wait(lambda:bool(f.targets),8);start_latency=f.targets[0]['time']-node.startup_requested;r=terminal()
 assert r['state']=='DONE' and r['mapping_complete'] and r['return_state']=='SUCCEEDED',r
 assert start_latency<5 and f.targets[0]['home'] is False and f.targets[-1]['home'] and f.serialize_count>=2
 results['autostart_early_completion_and_return']={'first_goal_after_ready_fixture_s':start_latency,'goals':f.targets,'phase':r['state']}
 # Exploration deadline preserves partial status even if return succeeds.
 new('time_limit');f.keep_open=True;wait(lambda:bool(f.targets));node.session_started=time.monotonic()-31;r=terminal()
 assert r['state']=='PARTIAL' and not r['mapping_complete'] and r['return_state']=='SUCCEEDED',r
 results['time_limit_returns_without_false_mapping_complete']=True
 # A blocked home route is a return failure, not a false mapping failure.
 new('return_blocked');f.home_mode='reject';r=terminal()
 assert r['state']=='PARTIAL' and r['mapping_complete'] and r['return_state']=='FAILED',r
 results['blocked_return_preserves_complete_map']=True
 # Return sensor fault cancels and saves, without retrying through bad inputs.
 new('return_fault');f.home_mode='hold';wait(lambda:any(t['home'] for t in f.targets));f.error='Missing/stale scan';f.enabled=False;r=terminal()
 assert r['state']=='FAULT' and r['return_state']=='FAILED' and f.cancelled>=1,r
 results['return_fault_cancels_and_stops']=True
 # Hard return deadline is independent of exploration deadline.
 new('return_timeout');f.home_mode='hold';wait(lambda:any(t['home'] for t in f.targets));node.return_deadline=time.monotonic()-.1;r=terminal()
 assert r['state']=='PARTIAL' and r['return_state']=='FAILED' and 'return_time_limit' in r['return_reason'],r
 results['return_deadline_cancels_goal']=True
 # An action success alone cannot pass a wrong final heading.
 new('wrong_home_heading');f.home_mode='bad_heading';node.c['return_max_attempts']=1;wait(lambda:node.phase=='RETURN_VERIFY' and node.stopped());node.verify_deadline=time.monotonic()-.1;r=terminal()
 assert r['state']=='PARTIAL' and r['return_state']=='FAILED',r
 results['heading_and_stop_verified_after_action_success']=True
 # No-frontier on an entirely unknown map must never be called DONE.
 new('unknown_map',autostart=False);f.unknown=True;time.sleep(1.4);service('start');time.sleep(6)
 assert not node.mapping_complete and node.phase not in ('DONE','PARTIAL'),node.phase
 service('pause');wait(lambda:node.phase=='PAUSED' and node.last_save is not None)
 results['empty_unknown_map_cannot_complete']=True
 # Waiting at start cannot silently continue for minutes.
 new('no_start_route',autostart=False);f.all_costs_blocked=True;time.sleep(1.4);service('start');wait(lambda:node.session_started is not None);node.session_started=time.monotonic()-11;r=terminal()
 assert r['state']=='PARTIAL' and r['mapping_finish_reason']=='no_safe_start_route_or_no_motion',r
 results['start_stall_is_bounded_and_reported']=True
 # Operator pause cancels a queued automatic start.
 new('cancel_autostart',autostart=False);f.error='Calibration not ready';node.phase='WAITING_INPUTS';service('pause');f.error='';time.sleep(1.5)
 assert node.phase=='PAUSED' and not f.targets and not f.enabled
 results['pause_cancels_queued_autostart']=True
 # Inputs timeout has no navigation or enable side effects.
 new('startup_timeout',autostart=False);f.error='Missing base health';node.phase='WAITING_INPUTS';node.startup_requested=time.monotonic()-11;r=terminal()
 assert r['state']=='FAULT' and not f.targets and not f.enabled
 results['startup_timeout_never_sends_motion']=True
 # A late action acceptance must be cancelled after an operator pause.
 new('late_acceptance',autostart=False);f.hold_all=True;f.accept_delay=1.5;time.sleep(1.3);service('start');wait(lambda:node.pending is not None and node.pending[0]=='nav_send');service('pause');wait(lambda:node.phase=='PAUSED' and node.last_save is not None);wait(lambda:f.cancelled>=1,5)
 assert not f.enabled and not node.get_publishers_info_by_topic('/cmd_vel')
 results['late_goal_acceptance_cancelled_after_pause']=True
 # Restarting an interrupted return retains the original home, not the new pose.
 new('resume_return',autostart=False,session={'resume_stage':'return','original_start_pose':[2.,2.,0.],'resume_mapping_complete':True,'resume_mapping_finish_reason':'reachable_frontiers_exhausted_stable'});f.x=3.2;time.sleep(1.4);service('start');r=terminal()
 assert r['state']=='DONE' and r['return_state']=='SUCCEEDED' and r['start_pose']==[2.,2.,0.] and f.targets and all(t['home'] for t in f.targets),r
 results['resume_return_keeps_original_start']=True
 (root/'result.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results,indent=2))
finally:
 close();f.hold=False;ex.shutdown(timeout_sec=4);f.planner.destroy();f.navigator.destroy();f.destroy_node();rclpy.try_shutdown();thread.join(timeout=2)
