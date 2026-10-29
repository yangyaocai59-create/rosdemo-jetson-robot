#!/usr/bin/env python3
"""Integration test with fake sensors/Nav2 in a separate localhost ROS domain."""
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

os.environ['ROS_DOMAIN_ID'] = '87'
os.environ['ROS_LOCALHOST_ONLY'] = '1'
os.environ.pop('FASTRTPS_DEFAULT_PROFILES_FILE', None)
os.environ.pop('FASTDDS_DEFAULT_PROFILES_FILE', None)

from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import TransformStamped
from geometry_msgs.msg import Twist
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry
import rclpy
from rclpy.action import ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from std_srvs.srv import SetBool
from tf2_ros import TransformBroadcaster


def wait_for(predicate, timeout=15):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError('Timed out waiting for test condition')


class FakeRobot(Node):
    def __init__(self):
        super().__init__('exploration_fake_robot')
        self.alive = True
        self.scan_enabled = True
        self.base_fault = False
        self.goal_count = 0
        self.cancel_count = 0
        self.last_state = {}
        group = ReentrantCallbackGroup()
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.grid = self.create_publisher(OccupancyGrid, '/global_costmap/costmap', qos)
        self.map = self.create_publisher(OccupancyGrid, '/map', qos)
        self.odom = self.create_publisher(Odometry, '/odom', 10)
        self.scan = self.create_publisher(LaserScan, '/scan', qos_profile_sensor_data)
        self.diagnostics = self.create_publisher(DiagnosticArray, '/diagnostics', 10)
        self.tf = TransformBroadcaster(self)
        self.state_sub = self.create_subscription(String, '/exploration/state', self.state, qos)
        self.control = self.create_client(SetBool, '/exploration/set_enabled', callback_group=group)
        self.server = ActionServer(self, NavigateToPose, '/navigate_to_pose', self.execute,
                                   cancel_callback=self.cancel_goal, callback_group=group)
        self.timer = self.create_timer(0.1, self.publish, callback_group=group)

    def state(self, msg):
        self.last_state = json.loads(msg.data)

    def cancel_goal(self, request):
        self.cancel_count += 1
        return CancelResponse.ACCEPT

    def execute(self, handle):
        self.goal_count += 1
        while self.alive and not handle.is_cancel_requested:
            time.sleep(0.02)
        if handle.is_cancel_requested:
            handle.canceled()
        else:
            handle.abort()
        return NavigateToPose.Result()

    def publish(self):
        stamp = self.get_clock().now().to_msg()
        grid = OccupancyGrid()
        grid.header.frame_id = 'map'
        grid.header.stamp = stamp
        grid.info.resolution = 0.05
        grid.info.width = grid.info.height = 40
        grid.info.origin.position.x = grid.info.origin.position.y = -1.0
        grid.info.origin.orientation.w = 1.0
        grid.data = [0 if 5 <= x < 35 and 5 <= y < 35 else -1
                     for y in range(40) for x in range(40)]
        self.grid.publish(grid)
        self.map.publish(grid)
        odom = Odometry()
        odom.header.frame_id = 'odom'
        odom.header.stamp = stamp
        odom.child_frame_id = 'base_footprint'
        odom.pose.pose.orientation.w = 1.0
        self.odom.publish(odom)
        transform = TransformStamped()
        transform.header.frame_id = 'map'
        transform.header.stamp = stamp
        transform.child_frame_id = 'base_footprint'
        transform.transform.rotation.w = 1.0
        self.tf.sendTransform(transform)
        diagnostics = DiagnosticArray()
        status = DiagnosticStatus()
        status.name = 'rosdemo_base/chassis'
        status.level = DiagnosticStatus.ERROR if self.base_fault else DiagnosticStatus.OK
        status.values = [KeyValue(key=k, value=v) for k, v in {
            'runtime_state_name': 'FAULT' if self.base_fault else 'IDLE',
            'runtime_fault': '5' if self.base_fault else '0',
            'runtime_fault_name': 'HEALTH_MANAGER' if self.base_fault else 'NONE',
            'controller_fault': '0',
            'health_fault_latched': 'true' if self.base_fault else 'false'}.items()]
        diagnostics.status = [status]
        self.diagnostics.publish(diagnostics)
        if self.scan_enabled:
            scan = LaserScan()
            scan.header.frame_id = 'laser'
            scan.header.stamp = stamp
            scan.range_min, scan.range_max = 0.05, 16.0
            scan.ranges = [1.0]*360
            self.scan.publish(scan)

    def enable(self, enabled):
        future = self.control.call_async(SetBool.Request(data=enabled))
        wait_for(future.done)
        response = future.result()
        assert response.success, response.message
        return response.message


def main():
    rclpy.init()
    fake = FakeRobot()
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(fake)
    # Fake real-mode command outlet in localhost domain 87. No hardware nodes.
    guard = Node('scan_cmd_vel_guard')
    guard_pub = guard.create_publisher(Twist, '/cmd_vel', 10)
    executor.add_node(guard)
    thread = threading.Thread(target=executor.spin, daemon=True)
    thread.start()
    share = Path(get_package_share_directory('rosdemo_exploration'))
    processes = []
    results = {}
    try:
        for name, command in (
            ('manager', ['ros2', 'run', 'rosdemo_exploration', 'exploration_session.py',
                         '--ros-args', '-p', 'max_run_s:=2.0', '-p', 'enable_motion:=true']),
            ('explorer', ['ros2', 'run', 'explore_lite', 'explore', '--ros-args',
                          '--params-file', str(share/'config/explore.yaml')])):
            log = open('/tmp/rosdemo_exploration_smoke_'+name+'.log', 'w')
            processes.append((subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                                start_new_session=True), log))
        wait_for(lambda: fake.last_state.get('ready_error') == '')
        time.sleep(2.5)
        assert fake.goal_count == 0, 'Paused startup emitted a goal'
        results['paused_startup_no_goals'] = True
        fake.enable(True)
        wait_for(lambda: fake.goal_count > 0)
        fake.enable(False)
        wait_for(lambda: fake.cancel_count > 0)
        count = fake.goal_count
        time.sleep(1.0)
        assert fake.goal_count == count, 'A late result restarted planning after pause'
        results['resume_goal_and_pause_cancel_no_restart'] = True
        fake.enable(True)
        wait_for(lambda: fake.goal_count > count)
        wait_for(lambda: 'time limit' in fake.last_state.get('reason', ''), timeout=5)
        assert not fake.last_state['enabled']
        results['bounded_runtime_pauses'] = True
        fake.enable(True)
        fake.scan_enabled = False
        wait_for(lambda: 'stale scan' in fake.last_state.get('reason', ''), timeout=5)
        assert not fake.last_state['enabled']
        results['stale_scan_pauses'] = True
        fake.scan_enabled = True
        wait_for(lambda: fake.last_state.get('ready_error') == '')
        fake.enable(True)
        fake.base_fault = True
        wait_for(lambda: 'Base fault' in fake.last_state.get('reason', ''), timeout=5)
        assert not fake.last_state['enabled']
        results['base_fault_pauses'] = True
        future = fake.control.call_async(SetBool.Request(data=True))
        wait_for(future.done)
        assert not future.result().success
        results['base_fault_blocks_restart_without_clear'] = True
        print(json.dumps(results, indent=2))
    finally:
        fake.alive = False
        for process, log in processes:
            if process.poll() is not None:
                log.close()
                continue
            os.killpg(process.pid, signal.SIGINT)
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
            log.close()
        executor.shutdown(timeout_sec=3)
        fake.destroy_node()
        guard.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
