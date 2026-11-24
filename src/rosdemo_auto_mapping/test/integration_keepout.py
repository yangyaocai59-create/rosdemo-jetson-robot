#!/usr/bin/python3
"""Actual Humble Nav2 global/local keepout filters, isolated synthetic sensors.

No base/lidar/SLAM driver, velocity producer, or action goal is launched.
"""
from pathlib import Path
import os,sys,json,time,subprocess,signal
import numpy as np,yaml
import rclpy
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
from lifecycle_msgs.srv import ChangeState
from nav_msgs.msg import OccupancyGrid,Odometry
from geometry_msgs.msg import TransformStamped
from geometry_msgs.msg import Polygon,Point32,Twist,PoseStamped
from nav_msgs.msg import Path as NavPath
from nav2_msgs.action import FollowPath
from rclpy.action import ActionClient
from nav2_simple_commander.footprint_collision_checker import FootprintCollisionChecker
from nav2_simple_commander.costmap_2d import PyCostmap2D
from sensor_msgs.msg import LaserScan
from tf2_ros import TransformBroadcaster
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.node import RoomMapper
from rosdemo_auto_mapping.core import configure_planning_clearance
assert os.environ['ROS_DOMAIN_ID']=='82' and os.environ['ROS_LOCALHOST_ONLY']=='1'
ws=Path('/home/jetson/rosdemo_jetson_ws');folder=Path(os.environ['ROOM_TEST_OUTPUT']);folder.mkdir(parents=True);os.environ['HOME']=str(folder/'test_home');Path.home().mkdir(exist_ok=True)
c=yaml.safe_load((ws/'src/rosdemo_auto_mapping/config/room.yaml').read_text());c['mode']='rectangle'
corner=os.environ.get('ROOM_TEST_CORNER')=='1'
if corner:c.update(rectangle=[0.,6.,-9.,0.],rectangle_anchor='start_corner')
(folder/'room.yaml').write_text(yaml.safe_dump(c));(folder/'session.json').write_text('{"autostart": false}');nav=configure_planning_clearance(yaml.safe_load((ws/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_text()),c)
for name in ['global_costmap','local_costmap']:
 p=nav[name][name]['ros__parameters'];p['filters']=['room_keepout'];p['room_keepout']={'plugin':'nav2_costmap_2d::KeepoutFilter','enabled':True,'filter_info_topic':'/auto_mapping/boundary_info','transform_tolerance':.2}
# The rolling local window spans the map boundary in this fixture.
nav['local_costmap']['local_costmap']['ros__parameters'].update(width=8,height=8)
(folder/'nav.yaml').write_text(yaml.safe_dump(nav));rclpy.init(args=[])
class Sensors(Node):
 def __init__(self):
  super().__init__('keepout_synthetic_sensors');q=QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL);self.map=self.create_publisher(OccupancyGrid,'/map',q);self.scan=self.create_publisher(LaserScan,'/scan',qos_profile_sensor_data);self.odom=self.create_publisher(Odometry,'/odom',10);self.tf=TransformBroadcaster(self);self.costs={};self.commands=[];self.subs=[self.create_subscription(OccupancyGrid,t,lambda m,t=t:self.costs.__setitem__(t,m),q) for t in ['/global_costmap/costmap','/local_costmap/costmap']];self.subs.append(self.create_subscription(Twist,'/isolated_keepout/cmd_vel',lambda m:self.commands.append([m.linear.x,m.angular.z]),10));self.timer=self.create_timer(.05,self.feed)
 def feed(self):
  stamp=self.get_clock().now().to_msg();g=OccupancyGrid();g.header.frame_id='map';g.header.stamp=stamp;g.info.resolution=.05;g.info.width=g.info.height=160;g.info.origin.position.x=g.info.origin.position.y=-4.;g.info.origin.orientation.w=1.;g.data=[0]*25600;self.map.publish(g)
  for parent,child in [('map','odom'),('odom','base_footprint'),('base_footprint','laser')]:
   t=TransformStamped();t.header.frame_id=parent;t.child_frame_id=child;t.header.stamp=stamp;t.transform.rotation.w=1.;self.tf.sendTransform(t)
  s=LaserScan();s.header.frame_id='laser';s.header.stamp=stamp;s.angle_min=-3.14;s.angle_max=3.14;s.angle_increment=6.28/360;s.range_min=.05;s.range_max=10.;s.ranges=[float('inf')]*361;self.scan.publish(s)
  o=Odometry();o.header.frame_id='odom';o.header.stamp=stamp;o.child_frame_id='base_footprint';o.pose.pose.orientation.w=1.;self.odom.publish(o)
s=Sensors();room=RoomMapper(folder);ex=MultiThreadedExecutor(num_threads=2);ex.add_node(s);ex.add_node(room);procs=[]
def spin(sec):
 end=time.monotonic()+sec
 while time.monotonic()<end:ex.spin_once(timeout_sec=.03)
def transition(target,num):
 client=s.create_client(ChangeState,'/'+target+'/change_state');assert client.wait_for_service(timeout_sec=5);q=ChangeState.Request();q.transition.id=num;f=client.call_async(q);end=time.monotonic()+15
 while not f.done() and time.monotonic()<end:ex.spin_once(timeout_sec=.03)
 assert f.done() and f.result() and f.result().success,(target,num)
def cell(m,x,y):
 col=int((x-m.info.origin.position.x)/m.info.resolution);row=int((y-m.info.origin.position.y)/m.info.resolution);return int(m.data[row*m.info.width+col])
def footprint_cost(m,x,y):
 checker=FootprintCollisionChecker();cost=PyCostmap2D(m)
 # OccupancyGrid publishes lethal as 100; the checker expects raw cost 254.
 cost.costmap=np.where(cost.costmap==100,254,cost.costmap).astype(np.uint8);checker.setCostmap(cost);poly=Polygon()
 for px,py in [(.17,.14),(.17,-.14),(-.175,-.14),(-.175,.14)]:
  p=Point32();p.x=px;p.y=py;poly.points.append(p)
 return checker.footprintCostAtPose(x,y,0.,poly)
try:
 for pkg,exe in [('nav2_planner','planner_server'),('nav2_controller','controller_server')]:
  f=(folder/(exe+'.log')).open('w');p=subprocess.Popen(['ros2','run',pkg,exe,'--ros-args','--params-file',str(folder/'nav.yaml'),'-r','cmd_vel:=/isolated_keepout/cmd_vel'],stdout=f,stderr=subprocess.STDOUT,start_new_session=True);procs.append((p,f))
 spin(3)
 for target in ['planner_server','controller_server']:transition(target,1);transition(target,3)
 end=time.monotonic()+15
 while len(s.costs)!=2 and time.monotonic()<end:ex.spin_once(timeout_sec=.05)
 spin(3);assert len(s.costs)==2;out={}
 for topic,m in s.costs.items():
  if corner:
   vals={'start_patch':cell(m,0,0),'interior':cell(m,2.,-2.),'outside_left':cell(m,2.,.1),'outside_rear':cell(m,-.1,-2.),'outside_patch':cell(m,-.6,0.),'start_full_footprint':footprint_cost(m,0.,0.),'left_crossing_footprint':footprint_cost(m,2.,-.1),'rear_crossing_footprint':footprint_cost(m,.1,-2.)}
   assert vals['start_patch']==0 and vals['interior']==0 and vals['outside_left']==100 and vals['outside_rear']==100 and vals['outside_patch']==100,(topic,vals)
   assert vals['start_full_footprint']==0 and vals['left_crossing_footprint']>=254 and vals['rear_crossing_footprint']>=254,(topic,vals)
  else:
   vals={'center':cell(m,0,0),'inside_safe':cell(m,2.4,0),'body_boundary_cost':footprint_cost(m,2.9,0),'outside_rectangle':cell(m,3.5,0)};assert vals['center']==0 and vals['inside_safe']==0 and vals['body_boundary_cost']>=254 and vals['outside_rectangle']==100,(topic,vals)
  out[topic]=vals
 if corner:
  assert not room.get_publishers_info_by_topic('/cmd_vel')
  client=ActionClient(s,FollowPath,'/follow_path');assert client.wait_for_server(timeout_sec=4)
  goal=FollowPath.Goal();goal.controller_id='FollowPath';goal.goal_checker_id='goal_checker';goal.path=NavPath();goal.path.header.frame_id='map';goal.path.header.stamp=s.get_clock().now().to_msg()
  for a in np.linspace(0.,1.,21):
   p=PoseStamped();p.header=goal.path.header;p.pose.position.x=.5*float(a);p.pose.position.y=-.5*float(a);p.pose.orientation.w=1.;goal.path.poses.append(p)
  future=client.send_goal_async(goal);spin(1);assert future.done() and future.result().accepted
  handle=future.result();spin(1);assert any(abs(vx)>.001 or abs(wz)>.001 for vx,wz in s.commands),'Controller must not see a false startup collision'
  cancel=handle.cancel_goal_async();spin(1);assert cancel.done();client.destroy();out['real_controller_can_start_in_isolated_topic']=True
  # Exercise the actual readiness latch without enabling any motion. The other
  # inputs are fresh fixture data; the independent heartbeat subscriber exists.
  from std_msgs.msg import Bool
  supervisor=Node('exploration_session');hb=supervisor.create_subscription(Bool,'/central_patrol/heartbeat',lambda m:None,10);ex.add_node(supervisor);spin(1)
  room.supervisor={'ready_error':'','external_navigation':True};room.super_received=time.monotonic();room.wheels=[0.]*4;room.wheels_received=time.monotonic()
  original_pose=room.get_pose;room.get_pose=lambda:[.5,-.5,0.]
  assert room.readiness()=='',room.readiness()
  assert room.corner_entry_completed and not room.corner_entry_active
  room.get_pose=original_pose;spin(3)
  for topic,m in s.costs.items():
   assert cell(m,0,0)==100 and cell(m,2.,-2.)==0,(topic,'entry patch must close')
  out['entry_patch_closed_in_both_costmaps']=True
  room.returning=True;room.corner_entry_active=True;room.publish_boundary();spin(3)
  for topic,m in s.costs.items():
   assert cell(m,0,0)==0 and footprint_cost(m,0.,0.)==0 and cell(m,2.,.1)==100,(topic,'Only the home patch may reopen during return')
  out['return_reopens_home_patch_with_full_footprint_clearance']=True
  ex.remove_node(supervisor);supervisor.destroy_node()
 assert not room.get_publishers_info_by_topic('/cmd_vel');out['no_cmd_vel_publisher']=True;out['real_humble_keepout_plugins']=True;(folder/'result.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out,indent=2))
finally:
 for p,f in procs:
  if p.poll() is None:
   os.killpg(p.pid,signal.SIGINT)
   try:p.wait(timeout=8)
   except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=4)
  f.close()
 ex.shutdown();room.pool.shutdown(wait=True);room.log.close();room.destroy_node();s.destroy_node();rclpy.try_shutdown()
