#!/usr/bin/python3
"""Isolated native ROS guard regression: publishes fixture sensors, never velocity."""
from pathlib import Path
import importlib.util,json,time
import rclpy
from rclpy.node import Node
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
from std_msgs.msg import Bool
from sensor_msgs.msg import LaserScan
from nav_msgs.msg import OccupancyGrid,Odometry
from geometry_msgs.msg import TransformStamped
from tf2_ros import TransformBroadcaster
from action_msgs.srv import CancelGoal
from std_srvs.srv import SetBool
p=Path(__file__).resolve().parents[1]/'scripts/exploration_session.py';spec=importlib.util.spec_from_file_location('guard',p);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class Fixture(Node):
 def __init__(self):
  super().__init__('isolated_guard_fixture');self.x=0.;self.hb=False;self.scan_on=True;self.map_offset=0.;self.cancels=0;self.resumes=[]
  self.scan_pub=self.create_publisher(LaserScan,'/scan',qos_profile_sensor_data);self.odom_pub=self.create_publisher(Odometry,'/odom',10);self.map_pub=self.create_publisher(OccupancyGrid,'/map',QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL));self.hb_pub=self.create_publisher(Bool,'/central_patrol/heartbeat',10);self.tf=TransformBroadcaster(self)
  self.cancel=self.create_service(CancelGoal,'/navigate_to_pose/_action/cancel_goal',self.cancel_cb);self.resume=self.create_subscription(Bool,'/explore/resume',lambda m:self.resumes.append(m.data),10);self.timer=self.create_timer(.04,self.feed)
 def cancel_cb(self,req,resp):self.cancels+=1;return resp
 def feed(self):
  now=self.get_clock().now();stamp=now.to_msg()
  if self.scan_on:
   m=LaserScan();m.header.stamp=stamp;m.header.frame_id='laser';m.range_min=.05;m.range_max=10.;m.ranges=[1.];self.scan_pub.publish(m)
  m=Odometry();m.header.stamp=stamp;m.header.frame_id='odom';m.child_frame_id='base_footprint';self.odom_pub.publish(m)
  m=OccupancyGrid();m.header.stamp=rclpy.time.Time(nanoseconds=now.nanoseconds-int(self.map_offset*1e9)).to_msg();m.header.frame_id='map';m.info.width=10;m.info.height=10;m.info.resolution=.05;m.data=[0]*100;self.map_pub.publish(m)
  t=TransformStamped();t.header.stamp=stamp;t.header.frame_id='map';t.child_frame_id='base_footprint';t.transform.translation.x=self.x;t.transform.rotation.w=1.;self.tf.sendTransform(t)
  if self.hb:self.hb_pub.publish(Bool(data=True))
def run(external):
 args=['--ros-args','-p','max_run_s:=2.5']
 if external:args+=['-p','external_navigation:=true','-p','patrol_bounds:=[-2.0,2.0,-2.0,2.0]']
 rclpy.init(args=args);g=mod.ExplorationSession();f=Fixture();ex=SingleThreadedExecutor();ex.add_node(g);ex.add_node(f)
 def spin(sec):
  end=time.monotonic()+sec
  while time.monotonic()<end:ex.spin_once(timeout_sec=.02)
 client=f.create_client(SetBool,'/exploration/set_enabled')
 def enable():
  future=client.call_async(SetBool.Request(data=True));end=time.monotonic()+2
  while not future.done() and time.monotonic()<end:ex.spin_once(timeout_sec=.02)
  assert future.done() and future.result();return future.result()
 results=[]
 try:
  end=time.monotonic()+5
  while g.readiness() and time.monotonic()<end:spin(.1)
  assert not g.readiness(),g.readiness();assert not f.get_publishers_info_by_topic('/cmd_vel')
  if external:
   response=enable();assert not response.success and 'heartbeat' in response.message;results.append('start_without_heartbeat_rejected')
   f.hb=True;spin(.2);assert enable().success;f.hb=False;spin(1.3);assert not g.enabled and 'heartbeat' in g.reason,g.reason;assert f.cancels;results.append('lost_heartbeat_cancels')
   f.hb=True;spin(.2);assert enable().success;f.x=3.;spin(.3);assert not g.enabled and 'outside patrol bounds' in g.reason,g.reason;results.append('boundary_exit_cancels')
   f.x=0.;spin(.2);f.map_offset=7.;spin(.2);response=enable();assert not response.success and 'stale map' in response.message,response.message;results.append('original_map_source_age_gate_preserved');f.map_offset=0.;spin(.2)
  assert enable().success;spin(2.8);assert not g.enabled and 'time limit' in g.reason,g.reason;results.append('independent_time_limit_cancels')
  assert enable().success;f.scan_on=False;spin(.6);assert not g.enabled and 'stale scan' in g.reason,g.reason;results.append('scan_loss_cancels')
  if external:assert not f.resumes,'External mode must never publish frontier resume/pause'
  else:assert True in f.resumes,'Default frontier mode must still resume explorer'
  return {'external':external,'passed':results,'cancel_requests':f.cancels,'velocity_publishers':0}
 finally:
  ex.remove_node(g);ex.remove_node(f);g.destroy_node();f.destroy_node();ex.shutdown();rclpy.shutdown()
if __name__=='__main__':
 result=[run(True),run(False)];print(json.dumps(result,indent=2))
