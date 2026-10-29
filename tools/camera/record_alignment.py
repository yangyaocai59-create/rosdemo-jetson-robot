#!/usr/bin/env python3
"""Read-only short static sensor capture; no hardware/control publishers."""
import argparse
import importlib.util
import json
from pathlib import Path
import time

import numpy as np
import rclpy
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import PointCloud2, LaserScan
from sensor_msgs_py import point_cloud2
from tf2_ros import Buffer, TransformListener, TransformException

parser = argparse.ArgumentParser()
parser.add_argument('--output', required=True)
parser.add_argument('--seconds', type=float, default=15)
args = parser.parse_args()
out = Path(args.output)
out.mkdir(parents=True, exist_ok=True)
source = Path(__file__).resolve().parents[2]/'src/rosdemo_depth_obstacles/scripts/depth_obstacles.py'
spec = importlib.util.spec_from_file_location('depth_filter', source)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
rclpy.init()
node = rclpy.create_node('static_alignment_observer')
buf = Buffer()
listener = TransformListener(buf, node)
times = {k: [] for k in ('cloud', 'scan', 'preview')}
last = {}


def receive(msg, key):
    times[key].append(time.monotonic())
    last[key] = msg


subs = []
for kind, topic, key in [
    (PointCloud2, '/camera/depth/color/points', 'cloud'),
    (PointCloud2, '/perception/depth/preview_points', 'preview'),
    (LaserScan, '/scan', 'scan')]:
    subs.append(node.create_subscription(kind, topic,
                lambda msg, k=key: receive(msg, k), qos_profile_sensor_data))
try:
    end = time.monotonic()+args.seconds
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=.1)
    report = {}
    for key, stamps in times.items():
        report[key] = dict(count=len(stamps),
            hz=(len(stamps)-1)/(stamps[-1]-stamps[0]) if len(stamps)>1 else None)
    if 'cloud' in last:
        msg = last['cloud']
        tf = buf.lookup_transform('base_footprint', msg.header.frame_id,
                                  Time.from_msg(msg.header.stamp)).transform
        xyz = point_cloud2.read_points_numpy(msg, field_names=('x', 'y', 'z')).reshape(-1, 3)
        xyz = xyz[np.isfinite(xyz).all(axis=1)]
        xyz = xyz[(xyz[:, 2]>.3) & (xyz[:, 2]<3)]
        t = tf.translation
        body = xyz @ module.rotation_matrix(tf.rotation).T + [t.x, t.y, t.z]
        np.savez_compressed(out/'cloud.npz', xyz_base_footprint=body)
        report['cloud'].update(frame=msg.header.frame_id, raw_points=msg.width*msg.height,
            valid_near_points=len(body),
            height_percentiles_m=np.percentile(body[:, 2], [1,5,25,50,75,95]).tolist() if len(body) else [],
            near_floor_points=int(np.sum(np.abs(body[:, 2])<.04)))
    if 'scan' in last:
        msg = last['scan']
        tf = buf.lookup_transform('base_footprint', msg.header.frame_id,
                                  Time.from_msg(msg.header.stamp)).transform
        ranges = np.asarray(msg.ranges)
        angles = msg.angle_min + np.arange(len(ranges))*msg.angle_increment
        valid = np.isfinite(ranges) & (ranges>=msg.range_min) & (ranges<=msg.range_max)
        xyz = np.column_stack([ranges[valid]*np.cos(angles[valid]),
                               ranges[valid]*np.sin(angles[valid]), np.zeros(sum(valid))])
        t = tf.translation
        body = xyz @ module.rotation_matrix(tf.rotation).T + [t.x,t.y,t.z]
        np.savez_compressed(out/'scan.npz', xyz_base_footprint=body)
        report['scan']['frame'] = msg.header.frame_id
    report['cmd_vel_publishers'] = node.count_publishers('/cmd_vel')
    (out/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))
finally:
    node.destroy_node()
    rclpy.shutdown()
