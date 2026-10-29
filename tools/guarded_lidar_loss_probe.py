#!/usr/bin/env python3
"""Simple interactive probe for the fail-closed scan velocity guard."""
import json
import time
import sys
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node('guarded_lidar_loss_probe')
    start = time.monotonic()
    scans, previews, wheels = [], [], []
    node.create_subscription(LaserScan, '/scan', lambda m: scans.append(time.monotonic()), qos_profile_sensor_data)
    node.create_subscription(Twist, '/navigation/cmd_vel_preview',
                             lambda m: previews.append((time.monotonic(), m.linear.x, m.angular.z)),
                             qos_profile_sensor_data)
    node.create_subscription(JointState, '/joint_states',
                             lambda m: wheels.append((time.monotonic(), list(m.velocity))),
                             qos_profile_sensor_data)
    publisher = node.create_publisher(Twist, '/navigation/cmd_vel_raw', 10)
    while publisher.get_subscription_count() < 1 or not scans:
        rclpy.spin_once(node, timeout_sec=.05)
        if time.monotonic() - start > 15:
            raise RuntimeError('isolated input or scan not discovered')
    deadline = time.monotonic() + 8
    next_publish = 0
    while time.monotonic() < deadline:
        now = time.monotonic()
        rclpy.spin_once(node, timeout_sec=.005)
        if now >= next_publish:
            msg = Twist()
            msg.linear.x = .04
            publisher.publish(msg)
            next_publish = now + .05
        if any(vx > .001 for _, vx, _ in previews):
            break
    ready = any(vx > .001 for _, vx, _ in previews)
    (out / 'ready.json').write_text(json.dumps({
        'ready': ready,
        'scan_count': len(scans),
        'preview_count': len(previews),
        'max_abs_wheel_speed': max((abs(v) for _, w in wheels for v in w), default=0),
    }, indent=2) + '\n')
    if not ready:
        raise RuntimeError('guard produced no nonzero preview baseline')
    print('READY', flush=True)
    stale_start = None
    end = time.monotonic() + 180
    next_publish = time.monotonic()
    while time.monotonic() < end:
        now = time.monotonic()
        rclpy.spin_once(node, timeout_sec=.005)
        if now >= next_publish:
            msg = Twist()
            msg.linear.x = .04
            publisher.publish(msg)
            next_publish = now + .05
        age = now - scans[-1] if scans else 999
        if age >= 1.5:
            stale_start = now
            break
    for _ in range(20):
        publisher.publish(Twist())
        rclpy.spin_once(node, timeout_sec=.05)
    zeros = [t for t, vx, wz in previews if stale_start is not None and t >= stale_start and abs(vx) + abs(wz) < 1e-6]
    result = {
        'ready': ready,
        'scan_count': len(scans),
        'preview_count': len(previews),
        'last_scan_age_s': (time.monotonic() - scans[-1]) if scans else None,
        'stale_detected': stale_start is not None,
        'zero_after_stale_count': len(zeros),
        'nonzero_after_stale_count': sum(vx > .001 for t, vx, wz in previews
                                         if stale_start is not None and t >= stale_start),
        'max_abs_wheel_speed': max((abs(v) for _, w in wheels for v in w), default=0),
        'actual_cmd_vel_publishers': [p.node_name for p in node.get_publishers_info_by_topic('/cmd_vel')],
    }
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
