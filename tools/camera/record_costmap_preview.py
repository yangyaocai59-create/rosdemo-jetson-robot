#!/usr/bin/env python3
"""Static costmap evidence in fixed target ROI, no services/control calls."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
import rclpy
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy

parser = argparse.ArgumentParser()
parser.add_argument('--output', required=True)
parser.add_argument('--seconds', type=float, default=10.)
args = parser.parse_args()
rclpy.init()
node = rclpy.create_node('static_costmap_observer')
records = {k: [] for k in ('camera', 'fused')}
qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                 durability=DurabilityPolicy.TRANSIENT_LOCAL)


def receive(msg, kind):
    grid = np.asarray(msg.data).reshape(msg.info.height, msg.info.width)
    xs = msg.info.origin.position.x+(np.arange(msg.info.width)+.5)*msg.info.resolution
    ys = msg.info.origin.position.y+(np.arange(msg.info.height)+.5)*msg.info.resolution
    roi = grid[np.ix_((ys>-.15)&(ys<.15), (xs>.85)&(xs<1.05))]
    records[kind].append(dict(received_monotonic=time.monotonic(),
        stamp_sec=msg.header.stamp.sec+msg.header.stamp.nanosec/1e9,
        roi_lethal=int(np.sum(roi==100)), roi_inflated=int(np.sum((roi>0)&(roi<100))),
        map_lethal=int(np.sum(grid==100)), frame=msg.header.frame_id))


subs = [node.create_subscription(OccupancyGrid, '/depth_preview/'+k+'/costmap',
         lambda msg, kind=k: receive(msg, kind), qos) for k in records]
try:
    end = time.monotonic()+args.seconds
    while time.monotonic()<end:
        rclpy.spin_once(node, timeout_sec=.1)
    report = dict(roi=dict(x_m=[.85, 1.05], y_m=[-.15, .15]),
                  cmd_vel_publishers=node.count_publishers('/cmd_vel'), maps=records)
    Path(args.output).write_text(json.dumps(report, indent=2)+'\n')
    for kind, rows in records.items():
        print(kind, 'messages=', len(rows), 'roi_lethal_min_max=',
              [min(r['roi_lethal'] for r in rows), max(r['roi_lethal'] for r in rows)]
              if rows else [], 'last=', rows[-1] if rows else None)
    print('cmd_vel publishers:', report['cmd_vel_publishers'])
finally:
    node.destroy_node()
    rclpy.shutdown()
