#!/usr/bin/env python3
"""Exercise and cancel a Nav2 goal only with verified isolated velocity output."""
import argparse
import json
import math
import signal
import time
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from nav2_msgs.action import NavigateToPose
from rcl_interfaces.srv import GetParameters
from rclpy.action import ActionClient
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan
from tf2_ros import Buffer, TransformListener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node('nav_preview_cancel_check')
    buffer = Buffer()
    listener = TransformListener(buffer, node)
    start = time.monotonic()
    rows, wheels, scans, subscriptions = [], [], [], []

    def command(topic, msg):
        rows.append(dict(elapsed=time.monotonic()-start, topic=topic,
                         vx=msg.linear.x, wz=msg.angular.z))

    for topic in ['/cmd_vel', '/navigation/cmd_vel_raw',
                  '/navigation/cmd_vel_smoothed', '/navigation/cmd_vel_preview']:
        subscriptions.append(node.create_subscription(
            Twist, topic, lambda msg, topic=topic: command(topic, msg), qos_profile_sensor_data))
    subscriptions.append(node.create_subscription(
        JointState, '/joint_states', lambda msg: wheels.append(list(msg.velocity)), qos_profile_sensor_data))
    subscriptions.append(node.create_subscription(
        LaserScan, '/scan', lambda msg: scans.append(time.monotonic()), qos_profile_sensor_data))
    parameters = node.create_client(GetParameters, '/collision_monitor/get_parameters')
    assert parameters.wait_for_service(timeout_sec=15)
    request = GetParameters.Request()
    request.names = ['cmd_vel_in_topic', 'cmd_vel_out_topic']
    future = parameters.call_async(request)
    rclpy.spin_until_future_complete(node, future, timeout_sec=10)
    assert future.done() and future.result()
    config = {k: v.string_value for k, v in zip(request.names, future.result().values)}
    assert config['cmd_vel_in_topic'] == '/navigation/cmd_vel_smoothed'
    assert config['cmd_vel_out_topic'] == '/navigation/cmd_vel_preview'
    end = time.monotonic()+12
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=.02)
        if len(wheels) >= 20 and scans and buffer.can_transform('map', 'base_footprint', rclpy.time.Time()):
            break
    assert len(wheels) >= 20 and all(abs(v) < 1e-9 for row in wheels[-20:] for v in row)
    assert scans and time.monotonic()-scans[-1] < .3
    assert not node.get_publishers_info_by_topic('/cmd_vel')
    preview_subscribers = node.get_subscriptions_info_by_topic('/navigation/cmd_vel_preview')
    assert not any(p.node_name == 'rosdemo_base_driver' for p in preview_subscribers)
    t = buffer.lookup_transform('map', 'base_footprint', rclpy.time.Time())
    q = t.transform.rotation
    yaw = math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))
    goal = NavigateToPose.Goal()
    goal.pose.header.frame_id = 'map'
    goal.pose.header.stamp = node.get_clock().now().to_msg()
    goal.pose.pose.position.x = t.transform.translation.x + .4*math.cos(yaw)
    goal.pose.pose.position.y = t.transform.translation.y + .4*math.sin(yaw)
    goal.pose.pose.orientation.z = math.sin(yaw/2)
    goal.pose.pose.orientation.w = math.cos(yaw/2)
    pre = dict(output=config, actual_cmd_vel_publishers=[],
               preview_subscribers=[p.node_name for p in preview_subscribers],
               goal_map_xy=[goal.pose.pose.position.x, goal.pose.pose.position.y],
               exercise_s=2.0, motion_enabled=False)
    (args.output/'precheck.json').write_text(json.dumps(pre, indent=2)+'\n')
    client = ActionClient(node, NavigateToPose, '/navigate_to_pose')
    assert client.wait_for_server(timeout_sec=10)
    handle = None
    cancel_at = None
    result = {}

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        future = client.send_goal_async(goal)
        rclpy.spin_until_future_complete(node, future, timeout_sec=8)
        assert future.done() and future.result() and future.result().accepted
        handle = future.result()
        completion = handle.get_result_async()
        goal_at = time.monotonic()-start
        end = time.monotonic()+2
        while time.monotonic() < end and not completion.done():
            rclpy.spin_once(node, timeout_sec=.01)
            assert not node.get_publishers_info_by_topic('/cmd_vel'), 'Real cmd_vel publisher appeared'
        cancel_at = time.monotonic()-start
        cancel = handle.cancel_goal_async()
        rclpy.spin_until_future_complete(node, cancel, timeout_sec=5)
        result['cancel_response_code'] = cancel.result().return_code if cancel.done() and cancel.result() else None
        rclpy.spin_until_future_complete(node, completion, timeout_sec=8)
        result['action_status'] = completion.result().status if completion.done() and completion.result() else None
        end = time.monotonic()+3
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=.01)
        result.update(goal_at_s=goal_at, cancel_requested_at_s=cancel_at)
    finally:
        if handle is not None:
            cleanup = handle.cancel_goal_async()
            rclpy.spin_until_future_complete(node, cleanup, timeout_sec=3)
        result['actual_cmd_vel_publishers'] = [p.node_name for p in node.get_publishers_info_by_topic('/cmd_vel')]
        result['max_abs_wheel_speed'] = max((abs(v) for row in wheels for v in row), default=None)
        result['topics'] = {}
        for topic in ['/cmd_vel', '/navigation/cmd_vel_raw', '/navigation/cmd_vel_smoothed', '/navigation/cmd_vel_preview']:
            samples = [r for r in rows if r['topic'] == topic]
            nonzero = [r for r in samples if abs(r['vx'])+abs(r['wz']) > 1e-6]
            last_nonzero = nonzero[-1]['elapsed'] if nonzero else -1
            zeros = [r for r in samples if cancel_at is not None and r['elapsed'] >= max(cancel_at, last_nonzero)
                     and abs(r['vx'])+abs(r['wz']) <= 1e-6]
            result['topics'][topic] = dict(count=len(samples), nonzero_count=len(nonzero),
                max_abs_vx=max((abs(r['vx']) for r in samples), default=0),
                max_abs_wz=max((abs(r['wz']) for r in samples), default=0),
                last=samples[-1] if samples else None,
                observed_zero_after_cancel_s=zeros[0]['elapsed']-cancel_at if zeros else None)
        (args.output/'samples.json').write_text(json.dumps(rows, indent=2)+'\n')
        (args.output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result, indent=2))
        client.destroy()
        node.destroy_node()
        rclpy.shutdown()
    assert result.get('cancel_response_code') == 0 and result.get('action_status') == 5
    assert not result['actual_cmd_vel_publishers'] and result['max_abs_wheel_speed'] == 0
    assert result['topics']['/cmd_vel']['count'] == 0
    assert result['topics']['/navigation/cmd_vel_preview']['nonzero_count'] > 0
    assert result['topics']['/navigation/cmd_vel_preview']['observed_zero_after_cancel_s'] is not None


if __name__ == '__main__':
    main()
