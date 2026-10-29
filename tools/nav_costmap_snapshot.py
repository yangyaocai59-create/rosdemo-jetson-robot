#!/usr/bin/env python3
"""Read-only scan/costmap snapshots for staged obstacle marking/clearing checks."""
import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan
from tf2_ros import Buffer, TransformListener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--duration', type=float, default=12)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node('costmap_snapshot_readonly')
    buffer = Buffer()
    listener = TransformListener(buffer, node)
    maps, map_counts, scans, ranges, wheels, commands = {}, {}, [], [], [], []
    start = time.monotonic()

    def on_grid(topic, msg):
        map_counts[topic] = map_counts.get(topic, 0) + 1
        maps[topic] = msg

    def on_scan(msg):
        scans.append(dict(elapsed=time.monotonic() - start,
                          stamp_ns=msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec,
                          frame=msg.header.frame_id, angle_min=msg.angle_min,
                          angle_increment=msg.angle_increment,
                          range_min=msg.range_min, range_max=msg.range_max))
        ranges.append(np.asarray(msg.ranges, dtype=np.float32))

    qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    subscriptions = []
    for topic in ['/local_costmap/costmap', '/global_costmap/costmap']:
        subscriptions.append(node.create_subscription(
            OccupancyGrid, topic, lambda msg, topic=topic: on_grid(topic, msg), qos))
    subscriptions.append(node.create_subscription(LaserScan, '/scan', on_scan, qos_profile_sensor_data))
    subscriptions.append(node.create_subscription(
        JointState, '/joint_states', lambda msg: wheels.append(list(msg.velocity)), qos_profile_sensor_data))
    subscriptions.append(node.create_subscription(
        Twist, '/cmd_vel', lambda msg: commands.append([msg.linear.x, msg.angular.z]), qos_profile_sensor_data))
    while time.monotonic() - start < args.duration:
        rclpy.spin_once(node, timeout_sec=.02)
    result = dict(duration_s=time.monotonic() - start, maps={}, map_message_counts=map_counts,
                  scans=scans, transforms={},
                  max_abs_wheel_speed=max((abs(v) for w in wheels for v in w), default=None),
                  actual_commands=commands,
                  actual_cmd_vel_publishers=[p.node_name for p in node.get_publishers_info_by_topic('/cmd_vel')])
    arrays = {'ranges': np.stack(ranges)} if ranges else {}
    for topic, msg in maps.items():
        key = topic.strip('/').replace('/', '_')
        arrays[key] = np.asarray(msg.data, dtype=np.int8).reshape(msg.info.height, msg.info.width)
        result['maps'][topic] = dict(frame=msg.header.frame_id, width=msg.info.width,
                                    height=msg.info.height, resolution=msg.info.resolution,
                                    origin=[msg.info.origin.position.x, msg.info.origin.position.y])
    for parent, child in [('base_footprint', 'laser'), ('map', 'base_footprint'),
                          ('odom', 'base_footprint')]:
        t = buffer.lookup_transform(parent, child, rclpy.time.Time())
        p, q = t.transform.translation, t.transform.rotation
        result['transforms'][parent + ' -> ' + child] = dict(
            xyz=[p.x, p.y, p.z], yaw=math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z)))
    (args.output / 'snapshot.json').write_text(json.dumps(result, indent=2) + '\n')
    np.savez_compressed(args.output / 'snapshot.npz', **arrays)
    print(json.dumps({k: v for k, v in result.items() if k != 'scans'}, indent=2))
    node.destroy_node()
    rclpy.shutdown()
    if len(maps) != 2 or not scans or result['max_abs_wheel_speed'] != 0 or result['actual_cmd_vel_publishers']:
        raise RuntimeError('Snapshot did not meet static preview preconditions; inspect saved evidence')


if __name__ == '__main__':
    main()
