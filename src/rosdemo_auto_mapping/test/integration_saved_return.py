#!/usr/bin/python3
"""Actual Humble planner on a saved map, isolated domain, no motion stack."""
from pathlib import Path
import hashlib,json,math,os,signal,subprocess,sys,time
import numpy as np
import yaml
from PIL import Image
import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
from rclpy.qos import QoSProfile,DurabilityPolicy,qos_profile_sensor_data
from geometry_msgs.msg import PoseStamped,TransformStamped
from lifecycle_msgs.srv import ChangeState
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.action import ComputePathToPose
from sensor_msgs.msg import LaserScan
from tf2_ros import TransformBroadcaster
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.node import RoomMapper
from rosdemo_auto_mapping.core import Grid,check_path,home_waypoints,configure_planning_clearance

assert os.environ['ROS_DOMAIN_ID']=='86' and os.environ['ROS_LOCALHOST_ONLY']=='1'
ws=Path('/home/jetson/rosdemo_jetson_ws')
folder=Path(os.environ['ROOM_TEST_OUTPUT']);folder.mkdir(parents=True)
os.environ['HOME']=str(folder/'test_home');Path.home().mkdir()
source=Path(os.environ['ROOM_SAVED_METADATA']);saved=json.loads(source.read_text())
prefix=Path(saved['map_prefix']);meta=yaml.safe_load(prefix.with_suffix('.yaml').read_text())
pixels=np.flipud(np.asarray(Image.open(prefix.parent/meta['image'])))
prob=1.-pixels.astype(float)/255.
data=np.where(prob>meta['occupied_thresh'],100,np.where(prob<meta['free_thresh'],0,-1)).astype(np.int16)
c=yaml.safe_load((ws/'src/rosdemo_auto_mapping/config/room.yaml').read_text())
c.update(mode=saved['mode'],rectangle=saved['rectangle'],rectangle_anchor=saved.get('config',{}).get('rectangle_anchor','start_corner'))
(folder/'room.yaml').write_text(yaml.safe_dump(c));(folder/'session.json').write_text('{"autostart": false}')
nav=configure_planning_clearance(yaml.safe_load((ws/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_text()),c)
params=nav['global_costmap']['global_costmap']['ros__parameters']
params.update(filters=['room_keepout'])
params['room_keepout']={'plugin':'nav2_costmap_2d::KeepoutFilter','enabled':True,'filter_info_topic':'/auto_mapping/boundary_info','transform_tolerance':.2}
(folder/'nav.yaml').write_text(yaml.safe_dump(nav))
rclpy.init(args=[])
class Fixture(Node):
    def __init__(self):
        super().__init__('saved_return_fixture')
        self.pub=self.create_publisher(OccupancyGrid,'/map',QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.scan=self.create_publisher(LaserScan,'/scan',qos_profile_sensor_data)
        self.tf=TransformBroadcaster(self);self.create_timer(.1,self.feed)
    def feed(self):
        stamp=self.get_clock().now().to_msg()
        g=OccupancyGrid();g.header.frame_id='map';g.header.stamp=stamp
        g.info.resolution=meta['resolution'];g.info.width=data.shape[1];g.info.height=data.shape[0]
        g.info.origin.position.x=meta['origin'][0];g.info.origin.position.y=meta['origin'][1];g.info.origin.orientation.w=1.
        g.data=data.ravel().tolist();self.pub.publish(g)
        for parent,child,pose in [('map','odom',[0,0,0]),('odom','base_footprint',saved['last_pose']),('base_footprint','laser',[.09,0.,math.pi])]:
            t=TransformStamped();t.header.frame_id=parent;t.child_frame_id=child;t.header.stamp=stamp
            t.transform.translation.x=float(pose[0]);t.transform.translation.y=float(pose[1])
            t.transform.rotation.z=math.sin(pose[2]/2);t.transform.rotation.w=math.cos(pose[2]/2);self.tf.sendTransform(t)
        # Fresh empty synthetic scan exercises the existing obstacle layer's
        # freshness requirement; the saved static map remains the obstacle source.
        scan=LaserScan();scan.header.frame_id='laser';scan.header.stamp=stamp
        scan.angle_min=-math.pi;scan.angle_max=math.pi;scan.angle_increment=2*math.pi/360
        scan.range_min=.05;scan.range_max=10.;scan.ranges=[float('inf')]*361;self.scan.publish(scan)
fixture=Fixture();room=RoomMapper(folder);room.returning=True;room.corner_entry_active=True;room.publish_boundary()
ex=MultiThreadedExecutor(num_threads=2);ex.add_node(fixture);ex.add_node(room)
def spin(sec):
    end=time.monotonic()+sec
    while time.monotonic()<end:ex.spin_once(timeout_sec=.03)
def wait(future,sec=15):
    end=time.monotonic()+sec
    while not future.done() and time.monotonic()<end:ex.spin_once(timeout_sec=.03)
    assert future.done(),'Fixture timed out'
    return future.result()
def pose_msg(pose):
    p=PoseStamped();p.header.frame_id='map';p.header.stamp=fixture.get_clock().now().to_msg()
    p.pose.position.x=float(pose[0]);p.pose.position.y=float(pose[1]);p.pose.orientation.z=math.sin(pose[2]/2);p.pose.orientation.w=math.cos(pose[2]/2)
    return p
proc=None
try:
    with (folder/'planner.log').open('w') as log:
        proc=subprocess.Popen(['ros2','run','nav2_planner','planner_server','--ros-args','--params-file',str(folder/'nav.yaml')],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        spin(3)
        client=fixture.create_client(ChangeState,'/planner_server/change_state');assert client.wait_for_service(timeout_sec=5)
        for transition in [1,3]:
            req=ChangeState.Request();req.transition.id=transition;assert wait(client.call_async(req)).success
        spin(3);planner=ActionClient(fixture,ComputePathToPose,'/compute_path_to_pose');assert planner.wait_for_server(timeout_sec=5)
        current=saved['last_pose'];targets=home_waypoints(current,saved['start_pose'],c)
        out={'saved_map':str(prefix),'source_sha256':hashlib.sha256(prefix.with_suffix('.pgm').read_bytes()).hexdigest(),'home':saved['start_pose'],'start':current,'targets':targets,'legs':[]}
        grid=Grid(data,meta['resolution'],tuple(meta['origin'][:2]))
        for i,target in enumerate(targets):
            goal=ComputePathToPose.Goal();goal.planner_id='GridBased';goal.use_start=True;goal.start=pose_msg(current);goal.goal=pose_msg(target)
            handle=wait(planner.send_goal_async(goal));assert handle.accepted
            result=wait(handle.get_result_async());assert result.status==4,('Planner failed',i,result.status)
            points=[(p.pose.position.x,p.pose.position.y) for p in result.result.path.poses]
            valid,why=check_path(points,grid,c,include_start=True)
            row={'leg':i,'points':len(points),'length_m':sum(math.dist(a,b) for a,b in zip(points,points[1:])),'path_check_passed':valid,'reason':why}
            out['legs'].append(row);(folder/f'path_{i}.json').write_text(json.dumps(points))
            (folder/'result.json').write_text(json.dumps(out,indent=2)+'\n')
            assert valid,row
            current=target
        assert not fixture.get_publishers_info_by_topic('/cmd_vel')
        out['no_cmd_vel_publisher']=True;out['real_humble_planner']=True
        (folder/'result.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out,indent=2))
finally:
    if proc:
        try:os.killpg(proc.pid,signal.SIGINT)
        except ProcessLookupError:pass
        try:proc.wait(timeout=3)
        except subprocess.TimeoutExpired:pass
        # ros2 run may exit before its executable; clean the isolated group too.
        try:os.killpg(proc.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        proc.wait(timeout=5)
    ex.shutdown();room.pool.shutdown(wait=True);room.log.close();room.destroy_node();fixture.destroy_node();rclpy.try_shutdown()
