"""Observe navigation for a continuous window after vision starts; read only."""
import json
import math
import time
from pathlib import Path

import rclpy
from nav_msgs.msg import Odometry
from sensor_msgs.msg import JointState, LaserScan
from std_msgs.msg import String
from std_srvs.srv import Trigger
from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy
from rclpy.time import Time
from tf2_ros import Buffer, TransformListener
from runtime.post_vision_checks import assess, valid_header


def cpu():
    values = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
    return sum(values), values[3]+values[4]


def memory_available():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1])/1024
    return None


def observe():
    rclpy.init(args=[])
    node = rclpy.create_node('runtime_post_vision_probe')
    rows = {'scan': [], 'odom': [], 'state': [], 'tf': []}
    wheels = []
    tf_errors = []
    start = time.monotonic()
    begin_cpu, begin_idle = cpu()
    memory_start = memory_available()
    tf_buffer = Buffer()
    listener = TransformListener(tf_buffer, node)
    active = node.create_client(Trigger, '/lifecycle_manager_navigation/is_active')
    def stamped(name, msg, limit):
        rows[name].append((time.monotonic(), valid_header(msg, node.get_clock().now().nanoseconds, limit)))
    def state(msg):
        try:
            value = json.loads(msg.data)
            valid = isinstance(value, dict) and value.get('enabled') is False and value.get('external_navigation') is True and value.get('ready_error') == ''
        except (TypeError, ValueError):
            valid = False
        rows['state'].append((time.monotonic(), valid))
    def wheel(msg):
        wheels.append((time.monotonic(), len(msg.velocity) == 4 and all(math.isfinite(v) and abs(v) <= 1e-6 for v in msg.velocity)))
    subs = [node.create_subscription(LaserScan, '/scan', lambda m: stamped('scan', m, .35), qos_profile_sensor_data),
            node.create_subscription(Odometry, '/odom', lambda m: stamped('odom', m, .5), qos_profile_sensor_data),
            node.create_subscription(String, '/exploration/state', state, QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)),
            node.create_subscription(JointState, '/joint_states', wheel, qos_profile_sensor_data)]
    try:
        # ROS discovery is not evidence of an actual input outage. Wait only
        # for initial discovery, then require a full uninterrupted window.
        discovery_deadline = start+4.5
        while time.monotonic() < discovery_deadline:
            rclpy.spin_once(node, timeout_sec=.03)
            if (all(rows[k] for k in ('scan','odom','state')) and wheels and
                    tf_buffer.can_transform('map','base_footprint',Time())):
                break
        window_start = time.monotonic()
        next_tf = window_start
        while time.monotonic()-window_start < 3.5:
            rclpy.spin_once(node, timeout_sec=.03)
            now = time.monotonic()
            if now >= next_tf:
                try:
                    tf = tf_buffer.lookup_transform('map', 'base_footprint', Time())
                    stamp = tf.header.stamp.sec*1000000000+tf.header.stamp.nanosec
                    age = (node.get_clock().now().nanoseconds-stamp)/1e9
                    valid = stamp > 0 and -.5 <= age <= .7
                    if not valid:
                        tf_errors.append({'age_s': age, 'reason':'age_out_of_range'})
                except Exception as exc:
                    valid = False
                    tf_errors.append({'reason':type(exc).__name__, 'detail':str(exc)[:200]})
                rows['tf'].append((now, valid))
                next_tf = now+.2
        end = time.monotonic()
        issues, stats = assess(rows, window_start, end)
        stats['discovery_s'] = window_start-start
        stats['tf_error_examples'] = tf_errors[:3]
        relevant = [(t, ok) for t, ok in wheels if t >= window_start]
        if (len(relevant)<2 or relevant[0][0] > window_start+.5 or end-relevant[-1][0]>.5 or
                any(b[0]-a[0]>.5 for a,b in zip(relevant,relevant[1:])) or
                not all(ok for _, ok in relevant)):
            issues.append('未持续确认四轮静止')
        if not active.service_is_ready():
            issues.append('导航生命周期管理器服务不可用')
        else:
            future = active.call_async(Trigger.Request())
            rclpy.spin_until_future_complete(node, future, timeout_sec=1)
            if not future.done() or future.exception() or not getattr(future.result(), 'success', False):
                issues.append('导航生命周期管理器未确认激活')
            if not future.done(): future.cancel()
        total, idle = cpu()
        stats['system_cpu_percent'] = 100*(1-(idle-begin_idle)/max(total-begin_cpu, 1))
        stats['memory_available_mib_start'] = memory_start
        stats['memory_available_mib_end'] = memory_available()
        return {'ready': not issues, 'issues': issues, 'task': 'stack_post_vision',
                'checked_unix_s': time.time(), 'window_s': end-window_start,
                'telemetry': stats, 'motion_submitted': False}
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
