#!/usr/bin/env python3
"""Explicit start/pause and a bounded first exploration session; no velocity output."""
import json
import math
import signal
import time
import secrets

from action_msgs.srv import CancelGoal
from diagnostic_msgs.msg import DiagnosticArray
from explore_lite_msgs.msg import ExploreStatus
from nav_msgs.msg import OccupancyGrid, Odometry
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool, String
from std_srvs.srv import SetBool
from tf2_ros import Buffer, TransformListener, TransformException


class ExplorationSession(Node):
    def __init__(self):
        super().__init__('exploration_session')
        self.declare_parameter('max_run_s', 60.0)
        self.declare_parameter('enable_motion', False)
        self.declare_parameter('external_navigation', False)
        self.declare_parameter('require_nav2_startup_ready', False)
        self.declare_parameter('expected_cmd_vel_publisher','scan_cmd_vel_guard')
        self.expected_cmd_vel_publisher=self.get_parameter('expected_cmd_vel_publisher').value
        if self.expected_cmd_vel_publisher not in ('scan_cmd_vel_guard','foundation_lease_guard'):
            raise ValueError('explicit supported final command publisher required')
        self.declare_parameter('tf_max_age_s', 1.0)
        self.tf_max_age = float(self.get_parameter('tf_max_age_s').value)
        if not math.isfinite(self.tf_max_age) or not 0.1 <= self.tf_max_age <= 1.0:
            raise ValueError('tf_max_age_s must be between 0.1 and 1.0 seconds')
        self.tf_observed_age = None
        self.declare_parameter('patrol_bounds', [0.0, 0.0, 0.0, 0.0])
        self.limit = float(self.get_parameter('max_run_s').value)
        if not math.isfinite(self.limit) or not 1.0 <= self.limit <= 3600.0:
            raise ValueError('max_run_s must be finite and between 1 and 3600')
        self.motion = self.get_parameter('enable_motion').value
        self.external = self.get_parameter('external_navigation').value
        self.bounds = list(self.get_parameter('patrol_bounds').value)
        if self.external and (len(self.bounds) != 4 or
                not all(math.isfinite(v) for v in self.bounds) or
                self.bounds[0] >= self.bounds[1] or self.bounds[2] >= self.bounds[3]):
            raise ValueError('External navigation requires xmin,xmax,ymin,ymax patrol bounds')
        self.heartbeat = None
        self.enabled = False
        self.reason = 'Paused at startup; no exploration goals sent'
        self.started = None
        self.last = {}
        self.headers = {}
        self.base_health_receive = None
        self.base_fault = ''
        self.subscriptions_keepalive = [
            self.create_subscription(LaserScan, '/scan', self.scan, qos_profile_sensor_data),
            self.create_subscription(Odometry, '/odom', self.odom, 10),
            self.create_subscription(OccupancyGrid, '/map', self.map,
                                     QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)),
            self.create_subscription(ExploreStatus, '/explore/status', self.status,
                                     QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)),
            self.create_subscription(DiagnosticArray, '/diagnostics', self.diagnostics, 20)]
        if self.external:
            self.subscriptions_keepalive.append(self.create_subscription(
                Bool, '/central_patrol/heartbeat', self.external_heartbeat, 10))
        self.tf = Buffer()
        self.listener = TransformListener(self.tf, self)
        self.resume = self.create_publisher(Bool, '/explore/resume', 10)
        self.cancel = self.create_client(CancelGoal, '/navigate_to_pose/_action/cancel_goal')
        self.state = self.create_publisher(String, '/exploration/state',
                                           QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.service = self.create_service(SetBool, '/exploration/set_enabled', self.control)
        self.timer = self.create_timer(0.1, self.tick)
        self.last_publish = 0.0
        self.observation_session = secrets.token_hex(16)
        self.observation_sequence = 0
        self.cancel_future = None
        self.get_logger().info(f'Exploration paused; mode={"real" if self.motion else "preview"}, '
                               f'external_navigation={self.external}, run limit={self.limit:.1f}s. '
                               'Start via /exploration/set_enabled.')

    def external_heartbeat(self, msg):
        self.heartbeat = time.monotonic() if msg.data else None

    def record(self, name, msg):
        self.last[name] = time.monotonic()
        self.headers[name] = msg.header.stamp.sec + msg.header.stamp.nanosec/1e9

    def scan(self, msg):
        if msg.header.frame_id and any(math.isfinite(r) and msg.range_min <= r <= msg.range_max
                                       for r in msg.ranges):
            self.record('scan', msg)

    def odom(self, msg):
        if msg.header.frame_id == 'odom' and msg.child_frame_id == 'base_footprint':
            self.record('odom', msg)

    def map(self, msg):
        if msg.header.frame_id == 'map' and msg.info.width and len(msg.data):
            self.record('map', msg)

    def status(self, msg):
        if not self.external and self.enabled and msg.status == ExploreStatus.EXPLORATION_COMPLETE:
            self.pause('Explorer reports no reachable frontiers; map coverage still needs review')

    def diagnostics(self, msg):
        for status in msg.status:
            if status.name != 'rosdemo_base/chassis':
                continue
            values = {v.key: v.value for v in status.values}
            self.base_health_receive = time.monotonic()
            fault = (values.get('runtime_state_name') in ('FAULT', 'ESTOP') or
                     values.get('runtime_fault', '0') != '0' or
                     values.get('controller_fault', '0') != '0' or
                     any(values.get(key) == 'true' for key in
                         ('health_fault_latched', 'estop_latched', 'estop_input_active')))
            self.base_fault = ('Base fault: '+values.get('runtime_fault_name', status.message)
                               if fault else '')
            if self.motion and self.enabled and self.base_fault:
                self.pause(self.base_fault)

    def readiness(self):
        return self.readiness_detail()[1]

    def readiness_detail(self):
        self.tf_observed_age = None
        if self.get_parameter('require_nav2_startup_ready').value:
            services = {name for name, _ in self.get_service_names_and_types()}
            if '/navigation/startup_ready' not in services:
                return 'NAV2_STARTUP_PENDING', 'Nav2 startup verification pending'
        mono = time.monotonic()
        now = self.get_clock().now().nanoseconds/1e9
        if self.external and self.enabled and (
                self.heartbeat is None or mono-self.heartbeat > 1.0):
            return 'HEARTBEAT_STALE', 'External navigation heartbeat missing/stale'
        if self.motion:
            if self.base_health_receive is None or mono-self.base_health_receive > 2.5:
                return 'BASE_HEALTH_STALE', 'Missing/stale base health diagnostics'
            if self.base_fault:
                return 'BASE_FAULT', self.base_fault
        for name, timeout in (('scan', 0.35), ('odom', 0.5), ('map', 6.0)):
            if (name not in self.last or mono-self.last[name] > timeout or
                    now-self.headers[name] > timeout or now-self.headers[name] < -0.5):
                return name.upper()+'_STALE', f'Missing/stale {name}'
        try:
            transform = self.tf.lookup_transform('map', 'base_footprint', rclpy.time.Time())
            stamp = transform.header.stamp.sec + transform.header.stamp.nanosec/1e9
            self.tf_observed_age = now-stamp
            if now-stamp > self.tf_max_age:
                return 'TF_STALE', 'Stale map to base TF'
            if self.external:
                p = transform.transform.translation
                if not (self.bounds[0] <= p.x <= self.bounds[1] and
                        self.bounds[2] <= p.y <= self.bounds[3]):
                    return 'OUTSIDE_BOUNDS', 'Vehicle outside patrol bounds'
        except TransformException:
            return 'TF_MISSING', 'Missing map to base TF'
        pubs = self.get_publishers_info_by_topic('/cmd_vel')
        expected = [self.expected_cmd_vel_publisher] if self.motion else []
        if sorted(p.node_name for p in pubs) != expected:
            return 'CMD_PUBLISHER_CONFLICT', 'Unexpected /cmd_vel publishers; close keyboards/duplicate stacks'
        if not self.external and self.resume.get_subscription_count() != 1:
            return 'EXPLORER_COUNT_INVALID', 'Expected exactly one exploration node'
        if self.external and set(self.get_node_names()) & {'explore_node'}:
            return 'EXPLORER_CONFLICT', 'Frontier explorer must be stopped for external navigation'
        if not self.cancel.service_is_ready():
            return 'CANCEL_SERVICE_UNAVAILABLE', 'Nav2 action cancellation service not ready'
        return 'NONE', ''

    def control(self, request, response):
        if not request.data:
            self.pause('Paused by operator')
            response.success, response.message = True, self.reason
            return response
        if self.enabled:
            response.success, response.message = False, 'Already exploring; timer not reset'
            return response
        error = self.readiness()
        if self.external and (self.heartbeat is None or time.monotonic()-self.heartbeat > 1.0):
            error = 'External navigation heartbeat missing/stale'
        if error:
            response.success, response.message = False, error
            return response
        self.enabled = True
        self.started = time.monotonic()
        self.reason = 'Exploration enabled' if self.motion else 'Isolated preview enabled'
        if not self.external:
            self.resume.publish(Bool(data=True))
        self.get_logger().info(self.reason)
        response.success, response.message = True, self.reason
        return response

    def pause(self, reason):
        was_enabled = self.enabled
        self.enabled = False
        self.reason = reason
        if not self.external:
            self.resume.publish(Bool(data=False))
        if self.cancel.service_is_ready():
            self.cancel_future = self.cancel.call_async(CancelGoal.Request())
        if was_enabled:
            self.get_logger().info(reason)

    def tick(self):
        now = time.monotonic()
        if self.enabled:
            error = self.readiness()
            if error:
                self.pause(error)
            elif now-self.started >= self.limit:
                self.pause('Configured exploration time limit reached')
        if now-self.last_publish >= 1.0:
            if not self.enabled and not self.external:
                self.resume.publish(Bool(data=False))
            ready_code, ready_error = self.readiness_detail()
            self.state.publish(String(data=json.dumps({
                'enabled': self.enabled, 'motion_output': self.motion,
                'reason': self.reason, 'ready_error': ready_error,
                'status_schema_version': 2, 'ready_error_code': ready_code,
                'control_observation': {'schema_version': 1,
                    'session': self.observation_session, 'sequence': self.observation_sequence,
                    'generated_monotonic_s': time.monotonic()},
                'tf_max_age_s': self.tf_max_age, 'tf_observed_age_s': self.tf_observed_age,
                'elapsed_s': now-self.started if self.started is not None else 0.0,
                'max_run_s': self.limit, 'external_navigation': self.external,
                'patrol_bounds': self.bounds if self.external else []})))
            self.observation_sequence += 1
            self.last_publish = now


def main():
    rclpy.init()
    node = ExplorationSession()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if rclpy.ok():
            node.pause('Session shutting down')
            until = time.monotonic()+0.5
            while time.monotonic() < until:
                rclpy.spin_once(node, timeout_sec=0.05)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
