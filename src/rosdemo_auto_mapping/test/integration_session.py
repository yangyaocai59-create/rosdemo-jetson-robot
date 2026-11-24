#!/usr/bin/python3
"""Run with ROS_DOMAIN_ID=81, LOCALHOST_ONLY=1. No hardware or cmd_vel output.

Real RoomMapper + synthetic fresh maps/TF/wheels + supervisor and action mocks.
Saves real OccupancyGrid through installed nav2 map_saver_cli, mock serial graph.
"""
from pathlib import Path
import json,math,os,sys,tempfile,time,threading
import numpy as np,yaml
import rclpy
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from rclpy.action import ActionServer
from rclpy.qos import QoSProfile,DurabilityPolicy
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.action import ComputePathToPose,NavigateToPose
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool,String
from std_srvs.srv import SetBool,Trigger
from slam_toolbox.srv import SerializePoseGraph
from tf2_ros import TransformBroadcaster
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.node import RoomMapper

assert os.environ.get('ROS_DOMAIN_ID')=='81' and os.environ.get('ROS_LOCALHOST_ONLY')=='1'
test_home=Path(os.environ['ROOM_TEST_OUTPUT'])/'test_home';test_home.mkdir(parents=True,exist_ok=True);os.environ['HOME']=str(test_home)
rclpy.init(args=[])
class Fixture(Node):
 def __init__(self):
  super().__init__('exploration_session');self.enabled=False;self.error='';self.x=2.;self.y=2.;self.cancel_count=0;self.nav_count=0;self.goal_positions=[];self.goal_times=[];self.fail_first=True;self.room_closed=False
  q=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL)
  self.map_pub=self.create_publisher(OccupancyGrid,'/map',q);self.cost_pub=self.create_publisher(OccupancyGrid,'/global_costmap/costmap',q);self.state=self.create_publisher(String,'/exploration/state',q);self.joint=self.create_publisher(JointState,'/joint_states',10);self.tf=TransformBroadcaster(self)
  self.heartbeat=self.create_subscription(Bool,'/central_patrol/heartbeat',lambda m:None,10)
  self.enable=self.create_service(SetBool,'/exploration/set_enabled',self.set_enabled);self.serial=self.create_service(SerializePoseGraph,'/slam_toolbox/serialize_map',self.save)
  self.plan=ActionServer(self,ComputePathToPose,'/compute_path_to_pose',execute_callback=self.compute)
  self.nav=ActionServer(self,NavigateToPose,'/navigate_to_pose',execute_callback=self.navigate)
  self.timer=self.create_timer(.05,self.feed)
 def set_enabled(self,q,r):self.enabled=q.data;r.success=True;r.message='fixture';return r
 def save(self,q,r):
  Path(q.filename+'.posegraph').write_bytes(b'FIXTURE, NOT REAL GRAPH');Path(q.filename+'.data').write_bytes(b'FIXTURE');r.result=0;return r
 def compute(self,h):
  q=h.request;r=ComputePathToPose.Result();r.path.header.frame_id='map'
  from geometry_msgs.msg import PoseStamped
  for a in np.linspace(0,1,30):
   p=PoseStamped();p.header.frame_id='map';p.pose.position.x=self.x+a*(q.goal.pose.position.x-self.x);p.pose.position.y=self.y+a*(q.goal.pose.position.y-self.y);p.pose.orientation.w=1.;r.path.poses.append(p)
  h.succeed();return r
 def navigate(self,h):
  self.nav_count+=1;self.goal_positions.append([h.request.pose.pose.position.x,h.request.pose.pose.position.y]);self.goal_times.append(time.monotonic())
  if self.fail_first:self.fail_first=False;h.abort();return NavigateToPose.Result()
  self.x=h.request.pose.pose.position.x;self.y=h.request.pose.pose.position.y;self.room_closed=True;h.succeed();return NavigateToPose.Result()
 def feed(self):
  stamp=self.get_clock().now().to_msg();a=np.full((100,120),-1,dtype=np.int16);a[10:90,10:90]=0;a[10:90,10]=100;a[10,10:90]=100;a[89,10:90]=100
  if self.room_closed:a[10:90,89]=100
  m=OccupancyGrid();m.header.frame_id='map';m.header.stamp=stamp;m.info.width=120;m.info.height=100;m.info.resolution=.05;m.info.origin.orientation.w=1.;m.data=a.ravel().astype(np.int8).tolist();self.map_pub.publish(m);self.cost_pub.publish(m)
  t=TransformStamped();t.header.frame_id='map';t.child_frame_id='base_footprint';t.header.stamp=stamp;t.transform.translation.x=self.x;t.transform.translation.y=self.y;t.transform.rotation.w=1.;self.tf.sendTransform(t)
  j=JointState();j.header.stamp=stamp;j.velocity=[0.]*4;self.joint.publish(j)
  self.state.publish(String(data=json.dumps({'enabled':self.enabled,'ready_error':self.error,'external_navigation':True,'reason':'fixture','motion_output':False})))
f=Fixture();ex=MultiThreadedExecutor(num_threads=3);ex.add_node(f);thread=threading.Thread(target=ex.spin,daemon=True);thread.start()
root=Path(os.environ['ROOM_TEST_OUTPUT']);root.mkdir(parents=True,exist_ok=True);config=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/room.yaml').read_text());config.update(max_duration_s=90.,completion_stable_s=15.,plan_period_s=1.,retry_delay_s=5.)
folder=root/'complete';folder.mkdir();(folder/'room.yaml').write_text(yaml.safe_dump(config));(folder/'session.json').write_text('{"autostart": false}');node=RoomMapper.__new__(RoomMapper)
# Provide constructor parameter through Node command arguments.
old=sys.argv;sys.argv=['room_mapper','--ros-args','-p','session_directory:='+str(folder)];node=RoomMapper(folder);sys.argv=old
ex.add_node(node)
def wait(pred,timeout):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  if pred():return
  time.sleep(.05)
 raise AssertionError('Timeout phase='+node.phase+' reason='+node.reason)
def call(name):
 c=f.create_client(Trigger,'/auto_mapping/'+name);assert c.wait_for_service(timeout_sec=3);future=c.call_async(Trigger.Request());wait(lambda:future.done(),5);assert future.result().success,future.result().message
try:
 wait(lambda:node.map is not None and node.supervisor and node.pose is not None,8);time.sleep(1.3)
 assert node.phase=='PAUSED' and f.nav_count==0,'No autostart'
 call('start');wait(lambda:bool(node.retry.rows),12);original_start=node.session_started;node.last_checkpoint=time.monotonic()-200
 wait(lambda:node.saved_count>=1 and node.phase not in ('STOPPING','SAVING'),25);assert node.session_started==original_start,'Checkpoint must not reset total task timer'
 wait(lambda:node.phase in ('DONE','FAULT','PARTIAL'),50)
 assert len(f.goal_times)>=2 and f.goal_times[1]-f.goal_times[0]>=5,'Blocked goal must retry after cooldown'
 assert node.phase=='DONE',node.reason;assert node.last_save and Path(node.last_save['map_prefix']+'.pgm').is_file();assert not f.enabled
 assert node.mapping_complete and node.return_state=='SUCCEEDED' and f.goal_positions[-1]==[2.,2.]
 assert not node.get_publishers_info_by_topic('/cmd_vel'),'Fixture must never publish motion'
 result={'explicit_start_only':True,'frontier_goal_sent':f.goal_positions,'stable_completion':True,'real_grid_saved':True,'mock_graph_only':True,'motion_publishers':[],'phase':node.phase,'temporary_blockage_retried':True,'periodic_save_and_resume':True,'total_timer_not_reset':True,'checked_return_to_original_start':True}
 # A second session checks latched sensor/supervisor fault is partial/fault, never complete.
 ex.remove_node(node);node.planner.destroy();node.navigator.destroy();node.listener.unregister();node.pool.shutdown(wait=True);node.log.close();node.destroy_node();time.sleep(2);f.room_closed=False;f.enabled=False
 folder=root/'fault';folder.mkdir();(folder/'room.yaml').write_text(yaml.safe_dump(config));(folder/'session.json').write_text('{"autostart": false}');sys.argv=['room_mapper','--ros-args','-p','session_directory:='+str(folder)];node=RoomMapper(folder);sys.argv=old;ex.add_node(node);wait(lambda:node.map is not None and node.pose is not None and node.supervisor,8);wait(lambda:node.get_node_names().count('room_mapper')==1,15);time.sleep(1.3);call('start');wait(lambda:node.phase not in ('PAUSED','STARTING','ARMING'),8);f.error='Base fault: HEALTH_MANAGER';f.enabled=False
 wait(lambda:node.phase in ('FAULT','PARTIAL'),35);assert node.phase=='FAULT';assert node.last_save and not node.last_save['mapping_complete'];result['fault_stops_and_saves_partial']=True
 (root/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
finally:
 ex.shutdown(timeout_sec=3);node.planner.destroy();node.navigator.destroy();node.listener.unregister();node.pool.shutdown(wait=True);node.log.close();node.destroy_node();f.destroy_node();rclpy.try_shutdown();thread.join(timeout=2)
