#!/usr/bin/env python3
"""Record detection metadata and offline search-policy decisions, without motion."""
import argparse
import collections
import json
import signal
import sys
import time
from pathlib import Path

import rclpy
from std_msgs.msg import String

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'camera'))
from search_policy import append_live_detection, latest_frame, object_candidate, repeated_object


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--duration', type=float, default=180.0)
    args = parser.parse_args()
    rclpy.init()
    node = rclpy.create_node('static_detection_trace')
    frames = collections.deque(maxlen=30)
    not_before = node.get_clock().now().nanoseconds
    stop = [False]
    signal.signal(signal.SIGINT, lambda *_: stop.__setitem__(0, True))
    with args.output.open('x', buffering=1) as output:
        def callback(msg):
            now = node.get_clock().now().nanoseconds
            try:
                incoming = json.loads(msg.data)
            except (ValueError, TypeError):
                incoming = {'status': 'invalid'}
            accepted = append_live_detection(frames, incoming, now, not_before)
            latest = latest_frame(frames, now)
            candidate = object_candidate(latest, now) if latest else None
            detected = [{'label': item.get('label'), 'confidence': item.get('confidence'),
                         'depth_z_m': item.get('depth_z_m'), 'box_xyxy': item.get('box_xyxy')}
                        for item in incoming.get('objects', []) if isinstance(item, dict)] if isinstance(incoming, dict) else []
            output.write(json.dumps({'received_ns': now, 'source_ns': incoming.get('stamp_ns'),
                                     'status': incoming.get('status'), 'accepted': accepted,
                                     'objects': detected, 'candidate': candidate is not None,
                                     'confirmed': repeated_object(list(frames), now),
                                     'motion_submitted': False}, ensure_ascii=False) + '\n')

        subscription = node.create_subscription(String, '/perception/objects', callback, 10)
        start = time.monotonic()
        while rclpy.ok() and not stop[0] and time.monotonic() - start < args.duration:
            rclpy.spin_once(node, timeout_sec=0.1)
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == '__main__':
    main()
