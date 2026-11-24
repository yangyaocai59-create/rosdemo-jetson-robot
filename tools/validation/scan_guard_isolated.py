#!/usr/bin/env python3
"""Exercise the candidate guard on unique synthetic topics, never a robot."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

import rclpy
from geometry_msgs.msg import Twist
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan

GUARD = Path('/tmp/rosdemo_nav_guard_v2_install/rosdemo_navigation/lib/rosdemo_navigation/scan_cmd_vel_guard.py')


def main():
    if len(sys.argv) != 2:
        raise SystemExit('usage: scan_guard_isolated.py OUTPUT_DIRECTORY')
    if os.environ.get('ROS_DOMAIN_ID') != '226' or os.environ.get('ROS_LOCALHOST_ONLY') != '1':
        raise SystemExit('requires local-only isolated ROS domain 226')
    if not GUARD.is_file():
        raise SystemExit('candidate guard missing; build isolated install first')
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    prefix = '/guard_validation_' + uuid.uuid4().hex
    input_topic, output_topic, scan_topic = (prefix + x for x in ('/input', '/output', '/scan'))
    argv = [sys.executable, str(GUARD), '--ros-args',
            '-p', 'input_topic:=' + input_topic,
            '-p', 'output_topic:=' + output_topic,
            '-p', 'scan_topic:=' + scan_topic]
    result = {'domain': 226, 'local_only': True, 'topics': [input_topic, output_topic, scan_topic],
              'real_devices_used': False, 'robot_cmd_vel_used': False}
    logs = (out / 'guard.log').open('w')
    process = subprocess.Popen(argv, stdout=logs, stderr=subprocess.STDOUT, start_new_session=True)
    rclpy.init()
    node = rclpy.create_node('scan_guard_isolated_client')
    scan_pub = node.create_publisher(LaserScan, scan_topic, qos_profile_sensor_data)
    cmd_pub = node.create_publisher(Twist, input_topic, 10)
    received = []
    last_scan = None
    node.create_subscription(Twist, output_topic,
                             lambda msg: received.append((time.monotonic(), msg.linear.x)), 10)

    def spin(duration, scan, command=True):
        nonlocal last_scan
        end = time.monotonic() + duration
        next_pub = 0.0
        while time.monotonic() < end:
            if process.poll() is not None:
                raise RuntimeError(f'guard exited: {process.returncode}')
            now = time.monotonic()
            if now >= next_pub:
                if scan == 'fresh':
                    msg = LaserScan()
                    msg.header.frame_id = 'laser'
                    msg.header.stamp = node.get_clock().now().to_msg()
                    msg.range_min, msg.range_max = .1, 12.0
                    msg.ranges = [1.0, float('inf')]
                    last_scan = msg
                    scan_pub.publish(msg)
                elif scan == 'replay' and last_scan is not None:
                    scan_pub.publish(last_scan)
                if command:
                    msg = Twist()
                    msg.linear.x = 0.11
                    cmd_pub.publish(msg)
                next_pub = now + .05
            rclpy.spin_once(node, timeout_sec=.01)

    def contains_since(start, predicate):
        return any(ts >= start and predicate(value) for ts, value in received)

    error = None
    try:
        start = time.monotonic()
        spin(3.0, 'fresh')
        result['fresh_forwards'] = contains_since(start + 1.0, lambda x: abs(x - .11) < 1e-6)
        stale = time.monotonic()
        spin(1.3, None)
        result['stale_outputs_zero'] = contains_since(stale + .55, lambda x: abs(x) < 1e-9)
        result['stale_never_forwards_after_settling'] = not contains_since(
            stale + .55, lambda x: abs(x) > 1e-9)
        recovered = time.monotonic()
        spin(1.3, 'fresh')
        result['fresh_recovers'] = contains_since(recovered + .3, lambda x: abs(x - .11) < 1e-6)
        replayed = time.monotonic()
        spin(1.0, 'replay')
        result['replayed_scan_outputs_zero'] = contains_since(replayed + .3, lambda x: abs(x) < 1e-9)
        result['replayed_scan_never_forwards_after_settling'] = not contains_since(
            replayed + .3, lambda x: abs(x) > 1e-9)
        recovered_again = time.monotonic()
        spin(1.0, 'fresh')
        result['fresh_recovers_after_replay'] = contains_since(
            recovered_again + .3, lambda x: abs(x - .11) < 1e-6)
    except Exception as exc:
        error = repr(exc)
    finally:
        os.killpg(process.pid, signal.SIGINT)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            error = error or 'candidate guard did not exit after SIGINT'
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=3)
        node.destroy_node()
        rclpy.try_shutdown()
        logs.close()
    text = (out / 'guard.log').read_text(errors='replace')
    result['stale_log'] = any('scan_fresh=false command_fresh=true' in line and 'output=zero' in line
                              for line in text.splitlines())
    result['fresh_log'] = any('scan_fresh=true command_fresh=true' in line and 'output=input' in line
                              for line in text.splitlines())
    result['replay_log'] = any('scan_reason=stamp_not_increasing' in line and 'output=zero' in line
                               for line in text.splitlines())
    result['exit_code'] = process.poll()
    result['error'] = error
    keys = ('fresh_forwards', 'stale_outputs_zero', 'stale_never_forwards_after_settling',
            'fresh_recovers', 'stale_log', 'fresh_log', 'replayed_scan_outputs_zero',
            'replayed_scan_never_forwards_after_settling', 'fresh_recovers_after_replay', 'replay_log')
    result['passed'] = error is None and all(result.get(k) is True for k in keys)
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
    if not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
