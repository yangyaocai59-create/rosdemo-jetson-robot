#!/usr/bin/python3
"""Existing actual Humble collision monitor; velocities confined to /test topics."""
from pathlib import Path
import os,json,time,signal,subprocess
import yaml,rclpy
from rclpy.node import Node
from lifecycle_msgs.srv import ChangeState
from geometry_msgs.msg import Twist,TransformStamped
from sensor_msgs.msg import LaserScan
from rclpy.qos import qos_profile_sensor_data
from tf2_ros import TransformBroadcaster
assert os.environ['ROS_DOMAIN_ID']=='83' and os.environ['ROS_LOCALHOST_ONLY']=='1'
ws=Path('/home/jetson/rosdemo_jetson_ws');folder=Path(os.environ['ROOM_TEST_OUTPUT']);folder.mkdir(parents=True);config=yaml.safe_load((ws/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_text());config={'collision_monitor':config['collision_monitor']};p=config['collision_monitor']['ros__parameters'];p['cmd_vel_in_topic']='/test/collision/in';p['cmd_vel_out_topic']='/test/collision/out';(folder/'params.yaml').write_text(yaml.safe_dump(config));rclpy.init(args=[]);n=Node('synthetic_obstacle_probe');tf=TransformBroadcaster(n);scan=n.create_publisher(LaserScan,'/scan',qos_profile_sensor_data);cmd=n.create_publisher(Twist,'/test/collision/in',10);rows=[];guard_rows=[];guard_sub=n.create_subscription(Twist,'/test/guard/out',lambda m:guard_rows.append({'at':time.monotonic(),'vx':m.linear.x,'wz':m.angular.z}),10);sub=n.create_subscription(Twist,'/test/collision/out',lambda m:rows.append({'at':time.monotonic(),'vx':m.linear.x,'wz':m.angular.z}),10);obstacle=False;scanning=True

def feed():
 stamp=n.get_clock().now().to_msg();t=TransformStamped();t.header.stamp=stamp;t.header.frame_id='odom';t.child_frame_id='base_footprint';t.transform.rotation.w=1.;tf.sendTransform(t);t=TransformStamped();t.header.stamp=stamp;t.header.frame_id='base_footprint';t.child_frame_id='laser';t.transform.rotation.w=1.;tf.sendTransform(t)
 if scanning:
  m=LaserScan();m.header.frame_id='laser';m.header.stamp=stamp;m.angle_min=-.5;m.angle_max=.5;m.angle_increment=.01;m.range_min=.05;m.range_max=10.;m.ranges=[float('inf')]*101
  if obstacle:
   for k in range(45,56):m.ranges[k]=.2
  scan.publish(m)
 m=Twist();m.linear.x=.15;cmd.publish(m)
timer=n.create_timer(.05,feed)
def spin(seconds):
 end=time.monotonic()+seconds
 while time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.02)
def transition(num):
 c=n.create_client(ChangeState,'/collision_monitor/change_state');assert c.wait_for_service(timeout_sec=5);q=ChangeState.Request();q.transition.id=num;f=c.call_async(q);end=time.monotonic()+8
 while not f.done() and time.monotonic()<end:rclpy.spin_once(n,timeout_sec=.02)
 assert f.done() and f.result().success
log=(folder/'monitor.log').open('w');proc=subprocess.Popen(['ros2','run','nav2_collision_monitor','collision_monitor','--ros-args','--params-file',str(folder/'params.yaml')],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
guard_log=(folder/'guard.log').open('w');guard=subprocess.Popen(['ros2','run','rosdemo_navigation','scan_cmd_vel_guard.py','--ros-args','-p','input_topic:=/test/collision/out','-p','output_topic:=/test/guard/out','-p','scan_timeout_s:=0.35'],stdout=guard_log,stderr=subprocess.STDOUT,start_new_session=True)
try:
 spin(2);transition(1);transition(3);spin(2);assert any(x['vx']>.14 for x in rows[-20:])
 obstacle=True;beg=time.monotonic();spin(1);z=next(x for x in rows if x['at']>=beg and x['vx']==0);stop_latency=z['at']-beg;assert all(x['vx']==0 for x in rows if x['at']>beg+.3)
 obstacle=False;spin(1);assert any(x['vx']>.14 for x in rows[-10:])
 scanning=False;spin(1);assert guard_rows[-1]['vx']==0;assert not n.get_publishers_info_by_topic('/cmd_vel')
 out={'obstacle_20cm_stops_actual_collision_monitor':True,'obstacle_clear_resumes_existing_command':True,'scan_loss_stops_at_independent_guard':True,'humble_collision_monitor_alone_ignores_stale_scan':rows[-1]['vx']>0,'first_zero_after_insertion_s':stop_latency,'actual_cmd_vel_publishers':[],'not_human_motion_or_real_stopping_distance_acceptance':True};(folder/'result.json').write_text(json.dumps(out,indent=2)+'\n');(folder/'commands.json').write_text(json.dumps(rows,indent=2)+'\n');print(json.dumps(out,indent=2))
finally:
 if guard.poll() is None:
  os.killpg(guard.pid,signal.SIGINT);guard.wait(timeout=6)
 guard_log.close()
 if proc.poll() is None:
  os.killpg(proc.pid,signal.SIGINT)
  try:proc.wait(timeout=8)
  except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=4)
 log.close();n.destroy_node();rclpy.try_shutdown()
