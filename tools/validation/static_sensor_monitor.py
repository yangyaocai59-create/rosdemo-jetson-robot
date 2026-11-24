#!/usr/bin/env python3
"""Observe static system health; subscribes only and never sends control messages."""
import argparse
import json
import signal
import time
from collections import Counter
from pathlib import Path

import rclpy
from nav_msgs.msg import Odometry
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan
from std_msgs.msg import String


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--duration', type=float, default=1200.0)
    args = parser.parse_args()
    rclpy.init()
    node = rclpy.create_node('static_observation_monitor')
    last, max_gap, counts, data = {}, {}, Counter(), {}
    stop = [False]
    start = time.monotonic()

    def tick(key):
        now = time.monotonic()
        if key in last:
            max_gap[key] = max(max_gap.get(key, 0), now - last[key])
        last[key] = now
        counts[key] += 1

    def scan(msg):
        tick('scan')
        data['scan_source_age_s'] = node.get_clock().now().nanoseconds / 1e9 - (msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9)

    def odom(msg):
        tick('odom')
        data['odom_source_age_s'] = node.get_clock().now().nanoseconds / 1e9 - (msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9)

    def wheels(msg):
        tick('wheels')
        data['wheel_max_abs'] = max((abs(v) for v in msg.velocity), default=None)

    def objects(msg):
        tick('objects')
        try:
            value = json.loads(msg.data)
            bottles = [o for o in value.get('objects', []) if o.get('label') == 'bottle']
            data['vision'] = {'status': value.get('status'), 'stamp_ns': value.get('stamp_ns'),
                              'bottles': len(bottles), 'valid_depth': sum(o.get('depth_z_m') is not None for o in bottles)}
        except (ValueError, TypeError):
            data['vision'] = {'status': 'malformed'}

    def health(msg):
        tick('health')
        try:
            value = json.loads(msg.data)
            data['health'] = {'diagnosis': value.get('diagnosis'), 'streams': value.get('streams')}
        except (ValueError, TypeError):
            data['health'] = {'status': 'malformed'}

    def supervisor(msg):
        tick('supervisor')
        try:
            value = json.loads(msg.data)
            data['supervisor'] = {k: value.get(k) for k in ('enabled', 'ready_error', 'ready_error_code')}
        except (ValueError, TypeError):
            data['supervisor'] = {'status': 'malformed'}

    subscriptions = [
        node.create_subscription(LaserScan, '/scan', scan, qos_profile_sensor_data),
        node.create_subscription(Odometry, '/odom', odom, qos_profile_sensor_data),
        node.create_subscription(JointState, '/joint_states', wheels, qos_profile_sensor_data),
        node.create_subscription(String, '/perception/objects', objects, 10),
        node.create_subscription(String, '/perception/health', health, 1),
        node.create_subscription(String, '/exploration/state', supervisor, 10),
    ]
    signal.signal(signal.SIGINT, lambda *_: stop.__setitem__(0, True))
    next_write = start
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', buffering=1) as output:
        while rclpy.ok() and not stop[0] and time.monotonic() - start < args.duration:
            rclpy.spin_once(node, timeout_sec=0.05)
            now = time.monotonic()
            if now < next_write:
                continue
            mem = next(int(x.split()[1]) for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')) / 1024
            temps = {}
            for zone in Path('/sys/class/thermal').glob('thermal_zone*'):
                try:
                    temps[(zone / 'type').read_text().strip()] = int((zone / 'temp').read_text()) / 1000
                except (OSError, ValueError, TypeError):
                    pass
            cpu = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
            row = {'unix_s': time.time(), 'elapsed_s': now - start, 'counts': dict(counts),
                   'age_s': {k: now - v for k, v in last.items()}, 'max_receive_gap_s': dict(max_gap),
                   'available_mib': mem, 'temperature_c': temps, 'cpu_total': sum(cpu),
                   'cpu_idle': cpu[3] + cpu[4], 'data': data}
            output.write(json.dumps(row, ensure_ascii=False) + '\n')
            next_write = now + 1
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
