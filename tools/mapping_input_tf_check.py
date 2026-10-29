#!/usr/bin/env python3
"""Read scan timestamps and installed TF. Humble uses message-only callbacks.

TF edge publishers are checked separately by tools/tf_source_observer.cpp.
This node never creates a command publisher.
"""
import argparse
import json
import math
from pathlib import Path
import statistics
import time

import rclpy
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformListener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    rclpy.init()
    node = rclpy.create_node('manual_slam_input_tf_check')
    buf = Buffer()
    listener = TransformListener(buf, node)
    scans = []

    def scan(msg):
        stamp = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec
        scans.append(dict(receive=time.monotonic(), stamp_ns=stamp,
            age_s=(node.get_clock().now().nanoseconds-stamp)*1e-9,
            frame=msg.header.frame_id, angle_min=msg.angle_min,
            angle_max=msg.angle_max, angle_increment=msg.angle_increment,
            range_min=msg.range_min, range_max=msg.range_max, n=len(msg.ranges),
            valid=sum(math.isfinite(x) and msg.range_min <= x <= msg.range_max for x in msg.ranges),
            nan=sum(math.isnan(x) for x in msg.ranges)))

    subscription = node.create_subscription(LaserScan, '/scan', scan, qos_profile_sensor_data)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=.02)
    assert len(scans) > 1, 'Insufficient scans'
    transforms = {}
    for parent, child in [('base_footprint', 'base_link'), ('base_link', 'imu_link'),
                          ('imu_link', 'laser'), ('base_footprint', 'laser'),
                          ('odom', 'base_footprint')]:
        transform = buf.lookup_transform(parent, child, Time())
        p, q = transform.transform.translation, transform.transform.rotation
        transforms[parent+' -> '+child] = dict(xyz=[p.x, p.y, p.z], xyzw=[q.x, q.y, q.z, q.w])
    gaps = [(b['stamp_ns']-a['stamp_ns'])*1e-9 for a, b in zip(scans, scans[1:])]
    result = dict(scan_count=len(scans), scan_hz=(len(scans)-1)/sum(gaps),
        scan_max_source_gap_s=max(gaps), scan_source_nonincreasing=sum(g <= 0 for g in gaps),
        scan_age_median_s=statistics.median(x['age_s'] for x in scans),
        scan_age_max_s=max(x['age_s'] for x in scans), scan_example=scans[-1],
        transforms=transforms, publishers={topic: [p.node_name for p in node.get_publishers_info_by_topic(topic)]
        for topic in ['/scan', '/odom', '/imu/data_raw', '/wheel/odometry', '/cmd_vel']})
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
    node.destroy_node()
    rclpy.shutdown()
    assert 8 <= result['scan_hz'] <= 12
    assert result['scan_source_nonincreasing'] == 0
    assert not result['publishers']['/cmd_vel']


if __name__ == '__main__':
    main()
