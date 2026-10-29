#!/usr/bin/python3
"""ONE isolated actual-Nav2 startup, saved-grid planning and orderly exit.

Isolated ROS domain, no hardware drivers or navigation motion goals.
Optional saved geometry uses fresh fixture timestamps and an empty scan.
Run with ROOM_TEST_OUTPUT and ROOM_TEST_NAV_PARAMS set to explicit paths.
"""
import json
import math
import importlib.util
import os
import re
from pathlib import Path
import signal
import subprocess
import time
import numpy as np

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy, qos_profile_sensor_data
from geometry_msgs.msg import TransformStamped, Twist
from lifecycle_msgs.srv import GetState
from nav_msgs.msg import OccupancyGrid, Odometry
from nav2_msgs.action import ComputePathToPose
from nav2_msgs.msg import CostmapFilterInfo
from sensor_msgs.msg import LaserScan
from tf2_ros import TransformBroadcaster
from rclpy.parameter import Parameter
import yaml
from rosdemo_auto_mapping.core import Grid, check_path, frontier_candidates, permitted_space, validate_config


assert os.environ.get('ROS_DOMAIN_ID') == '94'
assert os.environ.get('ROS_LOCALHOST_ONLY') == '1'
folder = Path(os.environ['ROOM_TEST_OUTPUT'])
folder.mkdir(parents=True, exist_ok=True)
params = Path(os.environ['ROOM_TEST_NAV_PARAMS'])
assert params.is_file()
nodes = ['collision_monitor', 'velocity_smoother', 'controller_server',
         'planner_server', 'bt_navigator']
root = Path(__file__).resolve().parents[2]
config = validate_config(yaml.safe_load(Path(os.environ.get('ROOM_TEST_ROOM_CONFIG',
    root / 'rosdemo_auto_mapping/config/room.yaml')).read_text()))
snapshot = json.loads(Path(os.environ['ROOM_TEST_SNAPSHOT']).read_text()) if os.environ.get('ROOM_TEST_SNAPSHOT') else None
if snapshot:
    archive = np.load(os.environ['ROOM_TEST_MAP'])
    saved_grid = Grid(archive['data'], float(archive['resolution']), tuple(archive['origin']))
    pose = snapshot['pose']
else:
    saved_grid = Grid(np.zeros((160,160), dtype=np.int16), .05, (-4.,-4.))
    pose = [0.,0.,0.]


def core_grid(message):
    return Grid(np.asarray(message.data, dtype=np.int16).reshape(
        message.info.height, message.info.width), message.info.resolution,
        (message.info.origin.position.x, message.info.origin.position.y))


rclpy.init(args=[])


class Sensors(Node):
    def __init__(self):
        super().__init__('nav2_startup_synthetic_sensors')
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.map_pub = self.create_publisher(OccupancyGrid, '/map', latched)
        self.scan_pub = self.create_publisher(LaserScan, '/scan', qos_profile_sensor_data)
        self.odom_pub = self.create_publisher(Odometry, '/odom', 10)
        self.tf_pub = TransformBroadcaster(self)
        self.mask_pub = self.create_publisher(OccupancyGrid, '/auto_mapping/boundary_mask', latched)
        self.info_pub = self.create_publisher(CostmapFilterInfo, '/auto_mapping/boundary_info', latched)
        self.last_map = self.last_scan = 0.0
        self.costmaps = {}
        self.cost_subs = [self.create_subscription(
            OccupancyGrid, topic, lambda m, t=topic: self.costmaps.__setitem__(t, m), latched)
            for topic in ['/global_costmap/costmap', '/local_costmap/costmap']]
        self.nonzero_commands = []
        self.sub = self.create_subscription(
            Twist, '/navigation/cmd_vel_preview', self.command, 10)
        self.timer = self.create_timer(0.02, self.feed)
        self.planner = ActionClient(self, ComputePathToPose, '/compute_path_to_pose')
        self.state_clients = {name: self.create_client(GetState, f'/{name}/get_state')
                              for name in nodes}

    def command(self, message):
        if abs(message.linear.x) > 1e-6 or abs(message.angular.z) > 1e-6:
            self.nonzero_commands.append([message.linear.x, message.angular.z])

    def feed(self):
        stamp = self.get_clock().now().to_msg()
        grid = OccupancyGrid()
        grid.header.frame_id = 'map'
        grid.header.stamp = stamp
        grid.info.resolution = saved_grid.resolution
        grid.info.height, grid.info.width = saved_grid.data.shape
        grid.info.origin.position.x, grid.info.origin.position.y = map(float, saved_grid.origin)
        grid.info.origin.orientation.w = 1.0
        grid.data = saved_grid.data.astype(np.int8).ravel().tolist()
        now = time.monotonic()
        if now-self.last_map >= 1.0:
            self.map_pub.publish(grid)
            mask = OccupancyGrid()
            mask.header = grid.header
            mask.info = grid.info
            rr, cc = np.indices(saved_grid.data.shape)
            x = saved_grid.origin[0]+(cc+.5)*saved_grid.resolution
            y = saved_grid.origin[1]+(rr+.5)*saved_grid.resolution
            allowed = permitted_space(x, y, config, False)
            mask.data = np.where(allowed, 0, 100).astype(np.int8).ravel().tolist()
            self.mask_pub.publish(mask)
            info = CostmapFilterInfo()
            info.header = grid.header
            info.type, info.base, info.multiplier = 0, 0.0, 1.0
            info.filter_mask_topic = '/auto_mapping/boundary_mask'
            self.info_pub.publish(info)
            self.last_map = now
        for parent, child in [('map', 'odom'), ('odom', 'base_footprint'),
                              ('base_footprint', 'laser')]:
            tf = TransformStamped()
            tf.header.frame_id = parent
            tf.header.stamp = stamp
            tf.child_frame_id = child
            tf.transform.rotation.w = 1.0
            if child == 'base_footprint':
                tf.transform.translation.x, tf.transform.translation.y = pose[:2]
                tf.transform.rotation.z = math.sin(pose[2]/2)
                tf.transform.rotation.w = math.cos(pose[2]/2)
            self.tf_pub.sendTransform(tf)
        scan = LaserScan()
        scan.header.frame_id = 'laser'
        scan.header.stamp = stamp
        scan.angle_min, scan.angle_max = -3.14, 3.14
        scan.angle_increment = 6.28 / 360
        scan.range_min, scan.range_max = 0.05, 10.0
        scan.ranges = [float('inf')] * 361
        if now-self.last_scan >= .1:
            self.scan_pub.publish(scan)
            self.last_scan = now
        odom = Odometry()
        odom.header.frame_id = 'odom'
        odom.child_frame_id = 'base_footprint'
        odom.header.stamp = stamp
        odom.pose.pose.position.x, odom.pose.pose.position.y = pose[:2]
        odom.pose.pose.orientation.z = math.sin(pose[2]/2)
        odom.pose.pose.orientation.w = math.cos(pose[2]/2)
        self.odom_pub.publish(odom)


sensor = Sensors()
session_path = Path(__file__).resolve().parents[2] / 'rosdemo_exploration/scripts/exploration_session.py'
spec = importlib.util.spec_from_file_location('startup_supervisor', session_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
supervisor = module.ExplorationSession()
supervisor.set_parameters([Parameter('require_nav2_startup_ready', value=True)])
results = []


def spin(seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        rclpy.spin_once(sensor, timeout_sec=0.03)


def wait_future(future, seconds=8):
    deadline = time.monotonic()+seconds
    while not future.done() and time.monotonic()<deadline:
        spin(.04)
    assert future.done(), 'Future timed out'
    return future.result()


def run(case, nav_params, expected_success):
    # No task can be enabled merely because its Nav2 action server appeared.
    assert supervisor.readiness() == 'Nav2 startup verification pending'
    log_path = folder / f'{case}.log'
    with log_path.open('w') as log:
        process = subprocess.Popen([
            'ros2', 'launch', 'rosdemo_navigation', 'navigation.launch.py',
            'enable_motion:=false', f'params_file:={nav_params}',
        ], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        started = time.monotonic()
        try:
            deadline = started + 42
            ready = False
            while time.monotonic() < deadline:
                spin(0.1)
                text = log_path.read_text()
                if 'NAV2_STARTUP_READY' in text:
                    ready = True
                    break
                if process.poll() is not None:
                    break
            assert ready == expected_success, (case, 'ready', ready, text[-4000:])
            elapsed = time.monotonic() - started
            if expected_success:
                assert process.poll() is None
                futures = {name: client.call_async(GetState.Request())
                           for name, client in sensor.state_clients.items()}
                deadline = time.monotonic() + 4
                while not all(f.done() for f in futures.values()) and time.monotonic() < deadline:
                    spin(0.05)
                assert all(f.done() for f in futures.values())
                states = {name: f.result().current_state.id for name, f in futures.items()}
                assert all(state == 3 for state in states.values()), states
                services = {name for name, _ in sensor.get_service_names_and_types()}
                assert '/navigate_to_pose/_action/cancel_goal' in services
                assert '/navigation/startup_ready' in services
                assert supervisor.readiness() != 'Nav2 startup verification pending'
                spin(2)
                assert len(sensor.costmaps) == 2
                grid = sensor.costmaps['/global_costmap/costmap']
                def cell(x, y):
                    col = int((x-grid.info.origin.position.x)/grid.info.resolution)
                    row = int((y-grid.info.origin.position.y)/grid.info.resolution)
                    return grid.data[row*grid.info.width+col]
                assert cell(2., 2.) == 100, 'Actual rectangle keepout must load'
                assert 0 <= cell(*pose[:2]) < 99, 'Recorded start must be traversable'
            else:
                assert 'NAV2_STARTUP_FAILED' in text
                assert 'Nav2 startup failed; stopping this launch without retry' in text
                deadline = time.monotonic() + 20
                while process.poll() is None and time.monotonic() < deadline:
                    spin(0.1)
                assert process.poll() is not None, 'Failed startup must terminate launch'
                states = None
            assert text.count('sending ONE Nav2 STARTUP') == 1
            assert not sensor.get_publishers_info_by_topic('/cmd_vel')
            assert not sensor.nonzero_commands
            planning = []
            if snapshot and not os.environ.get('ROOM_TEST_SHUTDOWN_ONLY'):
                actual_cost = core_grid(sensor.costmaps['/global_costmap/costmap'])
                analysis_started = time.monotonic()
                analysis = frontier_candidates(saved_grid, actual_cost, pose, config,
                                               visited_views=snapshot['visited'])
                analysis_seconds = time.monotonic()-analysis_started
                replay = dict(analysis=analysis, planning=planning, analysis_seconds=analysis_seconds,
                              fixture='Saved raw map/pose + freshly reconstructed Nav2 costmap; no dynamic obstacles')
                (folder/'frontier_replay.json').write_text(json.dumps(replay,indent=2)+'\n')
                assert analysis['frontier_components'] == 3
                assert analysis['candidates'], analysis
                assert sensor.planner.wait_for_server(timeout_sec=3)
                for candidate in analysis['candidates']:
                    goal = ComputePathToPose.Goal()
                    goal.planner_id, goal.use_start = 'GridBased', False
                    goal.goal.header.frame_id = 'map'
                    goal.goal.header.stamp = sensor.get_clock().now().to_msg()
                    goal.goal.pose.position.x = candidate['x']
                    goal.goal.pose.position.y = candidate['y']
                    goal.goal.pose.orientation.z = math.sin(candidate['yaw']/2)
                    goal.goal.pose.orientation.w = math.cos(candidate['yaw']/2)
                    handle = wait_future(sensor.planner.send_goal_async(goal))
                    assert handle.accepted
                    reply = wait_future(handle.get_result_async())
                    points = [(p.pose.position.x,p.pose.position.y) for p in reply.result.path.poses]
                    valid, reason = check_path(points, saved_grid, config)
                    row = dict(candidate=candidate, action_status=reply.status,
                               path_points=len(points), independently_safe=valid, reason=reason,
                               path_length_m=sum(math.dist(a,b) for a,b in zip(points,points[1:])))
                    planning.append(row)
                    (folder/'frontier_replay.json').write_text(json.dumps(replay,indent=2)+'\n')
                    assert reply.status == 4 and valid, row
            assert not sensor.get_publishers_info_by_topic('/cmd_vel')
            assert not sensor.nonzero_commands
            # Normal Ctrl+C. Keep fixture TF alive through lifecycle cleanup.
            stopped = time.monotonic()
            os.kill(process.pid, signal.SIGINT)
            while process.poll() is None and time.monotonic()-stopped < 18.:
                spin(.1)
            output = log_path.read_text()
            assert process.poll() is not None, output[-5000:]
            assert 'NAV2_LIFECYCLE_SHUTDOWN_ACKNOWLEDGED' in output, output[-5000:]
            assert 'NAV2_ORDERLY_PROCESS_EXIT code=0' in output, output[-5000:]
            assert 'SIGKILL' not in output and 'escalating' not in output, output[-5000:]
            assert output.count('sending ONE Nav2 STARTUP') == 1
            result = dict(case=case, ready=ready, ready_or_failure_seconds=elapsed,
                          lifecycle_states=states, real_cmd_vel_publishers=0,
                          nonzero_preview_commands=0, startup_requests=1,
                          supervisor_startup_latch_verified=True, actual_keepout_loaded=True,
                          frontier_paths_checked=len(planning), orderly_shutdown=True,
                          shutdown_seconds=time.monotonic()-stopped, launch_exit_code=process.returncode,
                          component_destruction='Deferred to OS process exit after lifecycle/context shutdown',
                          source='One isolated launch; saved static geometry, no hardware/driving')
            results.append(result)
            print(json.dumps(result), flush=True)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=3)
            spin(1.5)


try:
    spin(1)
    assert not sensor.get_publishers_info_by_topic('/cmd_vel')
    run('composed_startup_once', params, True)
    (folder / 'result.json').write_text(json.dumps(results, indent=2) + '\n')
finally:
    sensor.planner.destroy()
    supervisor.destroy_node()
    sensor.destroy_node()
    rclpy.try_shutdown()
