#!/usr/bin/env python3
"""Read only small detector diagnostics. Does not subscribe to images or control motion."""
import argparse
import json
from pathlib import Path
import time

import rclpy
from std_msgs.msg import String


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration', type=float, default=30)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not 5 <= args.duration <= 600:
        parser.error('--duration must be between 5 and 600 seconds')
    if args.output.exists():
        parser.error('Output already exists; choose a new file')
    rclpy.init()
    node = rclpy.create_node('vision_health_observer')
    start = time.monotonic()
    samples = []

    def receive(msg):
        try:
            data = json.loads(msg.data)
            if not isinstance(data, dict) or data.get('schema_version') != 1:
                return
        except (ValueError, TypeError):
            return
        if len(samples) < 1200:
            samples.append({'receive_elapsed_s': time.monotonic()-start, 'health': data})

    sub = node.create_subscription(String, '/perception/health', receive, 1)
    try:
        while rclpy.ok() and time.monotonic()-start < args.duration:
            rclpy.spin_once(node, timeout_sec=.1)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    result = {'duration_s': time.monotonic()-start, 'sample_count': len(samples),
              'received_health': bool(samples), 'motion_submitted': False,
              'last_health_receive_age_s': time.monotonic()-start-samples[-1]['receive_elapsed_s'] if samples else None,
              'last': samples[-1]['health'] if samples else None, 'samples': samples}
    result['health_stream_stale'] = not samples or result['last_health_receive_age_s'] > 2.0
    result['diagnosis_messages'] = (['视觉健康消息中断或过期，无法判断当前识别状态。']
        if result['health_stream_stale'] else
        result['last'].get('diagnosis_messages', ['当前视觉节点尚未提供细分诊断，请重启为新版本。']))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents overwriting evidence from another observer.
    with args.output.open('x') as out:
        json.dump(result, out, indent=2)
    print(json.dumps({k:v for k,v in result.items() if k != 'samples'}, indent=2))
    raise SystemExit(0 if samples else 1)


if __name__ == '__main__':
    main()
