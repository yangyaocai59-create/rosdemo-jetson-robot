#!/usr/bin/env python3
"""Read-only LaserScan, forwarding, diagnostics and USB presence evidence."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import statistics
import time

from diagnostic_msgs.msg import DiagnosticArray
import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan

from rosdemo_lidar.evidence import compare_scans, scan_digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration', type=float, default=900)
    parser.add_argument('--port', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--phase-file', type=Path, required=True)
    parser.add_argument('--stop-file', type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node('jetson_lidar_observer')
    start = time.monotonic()
    phase = 'baseline'
    frames = defaultdict(list)
    hashes = defaultdict(dict)
    diagnostics = []
    usb_events = []
    graph = []
    latest = {}
    qos = type(qos_profile_sensor_data)(depth=200,
        reliability=qos_profile_sensor_data.reliability,
        durability=qos_profile_sensor_data.durability)
    stream = args.output.with_suffix('.jsonl').open('w')

    def write(row):
        stream.write(json.dumps(row, allow_nan=False) + '\n')

    def scan(msg, topic):
        stamp = msg.header.stamp.sec * 1000000000 + msg.header.stamp.nanosec
        age = (node.get_clock().now().nanoseconds - stamp) / 1e9
        finite = [v for v in msg.ranges if math.isfinite(v) and msg.range_min <= v <= msg.range_max]
        row = {'topic': topic, 'phase': phase, 'received_s': time.monotonic()-start,
               'stamp_ns': stamp, 'source_age_s': age, 'frame': msg.header.frame_id,
               'angle_min': msg.angle_min, 'angle_max': msg.angle_max,
               'angle_increment': msg.angle_increment, 'scan_time': msg.scan_time,
               'time_increment': msg.time_increment, 'range_min': msg.range_min,
               'range_max': msg.range_max, 'range_count': len(msg.ranges),
               'finite_valid_count': len(finite),
               'nearest_valid_range_m': min(finite) if finite else None,
               'nan_ranges': sum(math.isnan(v) for v in msg.ranges)}
        frames[topic].append(row)
        hashes[topic][stamp] = scan_digest(msg)
        latest[topic] = row
        write({**row, 'ranges': [v if math.isfinite(v) else None for v in msg.ranges],
               'intensities': [v if math.isfinite(v) else None for v in msg.intensities]})

    def diagnostic(msg):
        for s in msg.status:
            if not s.name.endswith('/c1_supervisor/c1'):
                continue
            row = {'topic': '/diagnostics', 'phase': phase,
                   'received_s': time.monotonic()-start, 'name': s.name,
                   'level': s.level[0] if isinstance(s.level, bytes) else int(s.level),
                   'message': s.message, 'values': {v.key: v.value for v in s.values}}
            diagnostics.append(row)
            latest['diagnostic'] = row
            write(row)

    subscriptions = [node.create_subscription(LaserScan, topic,
        lambda msg, t=topic: scan(msg, t), qos) for topic in ('/scan', '/_c1_raw_scan')]
    subscriptions.append(node.create_subscription(DiagnosticArray, '/diagnostics', diagnostic, 20))
    next_progress = 0
    last_present = None
    try:
        while rclpy.ok() and time.monotonic()-start < args.duration and not args.stop_file.exists():
            if args.phase_file.exists():
                phase = args.phase_file.read_text().strip() or 'baseline'
            rclpy.spin_once(node, timeout_sec=0.05)
            now = time.monotonic()-start
            present = Path(args.port).exists()
            if present != last_present:
                event = {'topic': 'usb_presence', 'phase': phase, 'received_s': now,
                         'present': present, 'resolved': str(Path(args.port).resolve())}
                usb_events.append(event)
                write(event)
                last_present = present
            if now >= next_progress:
                publishers = {}
                for topic in ('/scan', '/_c1_raw_scan', '/cmd_vel', '/tf', '/tf_static'):
                    publishers[topic] = [p.node_namespace.rstrip('/') + '/' + p.node_name
                                        for p in node.get_publishers_info_by_topic(topic)]
                snapshot = {'topic': 'graph', 'phase': phase, 'received_s': now,
                            'publishers': publishers}
                graph.append(snapshot)
                write(snapshot)
                progress = {'elapsed_s': now, 'phase': phase,
                            'counts': {t: len(r) for t, r in frames.items()},
                            'latest': latest, 'usb_events': usb_events,
                            'publishers': publishers}
                args.output.with_suffix('.progress.json').write_text(json.dumps(progress, indent=2)+'\n')
                stream.flush()
                next_progress = now+3
    except KeyboardInterrupt:
        pass
    finally:
        stream.close()
        report = {'duration_observed_s': time.monotonic()-start, 'port': args.port,
                  'usb_events': usb_events, 'graphs': graph,
                  'diagnostics': diagnostics, 'topics': {}}
        for topic, rows in frames.items():
            if not rows:
                continue
            stamps = [r['stamp_ns'] for r in rows]
            gaps = [(b-a)/1e9 for a, b in zip(stamps, stamps[1:])]
            report['topics'][topic] = {
                'count': len(rows), 'frames': sorted({r['frame'] for r in rows}),
                'stamp_hz': (len(rows)-1)/((stamps[-1]-stamps[0])/1e9) if len(rows)>1 else None,
                'max_stamp_gap_s': max(gaps, default=None),
                'nonincreasing_stamps': sum(g<=0 for g in gaps),
                'max_source_age_s': max(r['source_age_s'] for r in rows),
                'median_source_age_s': statistics.median(r['source_age_s'] for r in rows),
                'min_valid_ranges': min(r['finite_valid_count'] for r in rows),
                'first_scan': rows[0], 'last_scan': rows[-1]}
        report['forwarding'] = compare_scans(hashes['/_c1_raw_scan'], hashes['/scan'])
        args.output.write_text(json.dumps(report, indent=2)+'\n')
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
