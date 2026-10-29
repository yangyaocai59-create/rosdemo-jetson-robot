#!/usr/bin/env python3
"""Record filtered point availability and fixed front-target ROI, without control."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2

parser = argparse.ArgumentParser()
parser.add_argument('--output', required=True)
parser.add_argument('--seconds', type=float, default=12.)
args = parser.parse_args()
rclpy.init()
node = rclpy.create_node('filtered_preview_observer')
times, counts, last = [], [], {}


def receive(msg):
    times.append(time.monotonic())
    a = point_cloud2.read_points_numpy(msg, field_names=('x', 'y', 'z')).reshape(-1, 3)
    target = (a[:, 0]>.85) & (a[:, 0]<1.05) & (np.abs(a[:, 1])<.15)
    counts.append(int(target.sum()))
    last['cloud'] = msg
    last['points'] = a


def diagnostic(msg):
    last['diagnostic'] = msg


subs = [node.create_subscription(PointCloud2, '/perception/depth/obstacles',
                                 receive, qos_profile_sensor_data),
        node.create_subscription(DiagnosticArray, '/perception/depth/diagnostics',
                                 diagnostic, 5)]
try:
    end = time.monotonic()+args.seconds
    while time.monotonic()<end:
        rclpy.spin_once(node, timeout_sec=.1)
    report = dict(messages=len(times),
                  hz=(len(times)-1)/(times[-1]-times[0]) if len(times)>1 else None,
                  cmd_vel_publishers=node.count_publishers('/cmd_vel'),
                  target_roi_base_footprint_m=dict(x=[.85, 1.05], y=[-.15, .15]),
                  target_points_min_max=[min(counts), max(counts)] if counts else [])
    if 'points' in last:
        a = last['points']
        report.update(frame=last['cloud'].header.frame_id, obstacle_points=len(a),
                      height_min_max_m=[float(a[:, 2].min()), float(a[:, 2].max())]
                      if len(a) else [])
    if 'diagnostic' in last:
        report['diagnostic'] = [dict(message=s.message,
            values={v.key: v.value for v in s.values}) for s in last['diagnostic'].status]
    Path(args.output).write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))
finally:
    node.destroy_node()
    rclpy.shutdown()
