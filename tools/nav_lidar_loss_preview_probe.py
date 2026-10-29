#!/usr/bin/env python3
"""Bounded scan-loss diagnostic with input to isolated Nav2 velocity preview only."""
import argparse
import json
import time
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from rcl_interfaces.srv import GetParameters
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node('lidar_loss_isolated_preview_probe')
    start = time.monotonic()
    scans, wheels, outputs, real = [], [], [], []

    def on_scan(msg):
        scans.append(dict(elapsed=time.monotonic()-start,
                          stamp_ns=msg.header.stamp.sec*10**9+msg.header.stamp.nanosec))

    def on_output(msg):
        outputs.append(dict(elapsed=time.monotonic()-start, vx=msg.linear.x,
                            wz=msg.angular.z, scan_receive_age_s=(time.monotonic()-start-scans[-1]['elapsed']) if scans else None))

    subscriptions = [
        node.create_subscription(LaserScan, '/scan', on_scan, qos_profile_sensor_data),
        node.create_subscription(JointState, '/joint_states',
                                 lambda m: wheels.append(list(m.velocity)), qos_profile_sensor_data),
        node.create_subscription(Twist, '/navigation/cmd_vel_preview', on_output, qos_profile_sensor_data),
        node.create_subscription(Twist, '/cmd_vel',
                                 lambda m: real.append([m.linear.x,m.angular.z]), qos_profile_sensor_data),
    ]
    client = node.create_client(GetParameters, '/collision_monitor/get_parameters')
    assert client.wait_for_service(timeout_sec=15)
    request = GetParameters.Request()
    request.names = ['cmd_vel_in_topic','cmd_vel_out_topic','source_timeout']
    future = client.call_async(request)
    rclpy.spin_until_future_complete(node, future, timeout_sec=10)
    assert future.done() and future.result()
    values = future.result().values
    assert values[0].string_value == '/navigation/cmd_vel_smoothed'
    assert values[1].string_value == '/navigation/cmd_vel_preview'
    end = time.monotonic()+12
    while time.monotonic()<end:
        rclpy.spin_once(node, timeout_sec=.02)
        if len(scans)>=10 and len(wheels)>=10:
            break
    assert len(scans)>=10 and wheels and time.monotonic()-start-scans[-1]['elapsed']<.3
    assert all(abs(v)<1e-9 for w in wheels[-10:] for v in w)
    assert not node.get_publishers_info_by_topic('/cmd_vel')
    assert not any(p.node_name=='rosdemo_base_driver' for p in node.get_subscriptions_info_by_topic('/navigation/cmd_vel_preview'))
    publisher = node.create_publisher(Twist, '/navigation/cmd_vel_raw', 10)
    end = time.monotonic()+8
    while publisher.get_subscription_count()<1 and time.monotonic()<end:
        rclpy.spin_once(node, timeout_sec=.02)
    assert publisher.get_subscription_count()>0
    (args.output/'precheck.json').write_text(json.dumps(dict(
        source_timeout_s=values[2].double_value, input_topic='/navigation/cmd_vel_raw',
        output_topic='/navigation/cmd_vel_preview', real_cmd_vel_publishers=[],
        constant_probe_vx_m_s=.04, maximum_wait_s=180, motion_enabled=False),indent=2)+'\n')
    ready = False
    sent = 0
    reason = 'maximum wait expired'
    injection_stop = None
    probe_start = time.monotonic()-start
    next_publish = time.monotonic()
    last_checkpoint = 0
    try:
        end = time.monotonic()+180
        while time.monotonic()<end:
            rclpy.spin_once(node, timeout_sec=.005)
            now = time.monotonic()
            assert not node.get_publishers_info_by_topic('/cmd_vel'), 'Real output publisher appeared'
            assert all(abs(v)<1e-9 for w in wheels[-5:] for v in w), 'Wheel motion observed'
            if now>=next_publish:
                msg = Twist()
                msg.linear.x = .04
                publisher.publish(msg)
                sent += 1
                next_publish = now+.05
            recent_nonzero = [v for v in outputs[-30:] if v['vx']>.001]
            if not ready and len(recent_nonzero)>=5:
                (args.output/'ready.json').write_text(json.dumps(dict(
                    ready=True, real_motion=False, output_isolated=True,
                    observed_nonzero_preview=True, ready_elapsed_s=now-start),indent=2)+'\n')
                ready=True
                print('READY: isolated preview active, physical wheels stationary',flush=True)
            if not ready and now-start-probe_start>8:
                raise RuntimeError('No nonzero isolated preview baseline; do not unplug yet')
            age = now-start-scans[-1]['elapsed']
            if ready and age>=1.5:
                reason='scan missing for1.5s; stale-source observation window complete'
                break
            if now-last_checkpoint>2:
                (args.output/'checkpoint.json').write_text(json.dumps(dict(
                    elapsed=now-start, ready=ready, last_scan_age_s=age,
                    last_preview=outputs[-1] if outputs else None),indent=2)+'\n')
                last_checkpoint=now
    finally:
        injection_stop=time.monotonic()-start
        for _ in range(25):
            publisher.publish(Twist())
            rclpy.spin_once(node, timeout_sec=.05)
        late = [v for v in outputs if v['elapsed']<injection_stop and v['scan_receive_age_s'] is not None and v['scan_receive_age_s']>.7]
        result=dict(reason=reason, ready=ready, sent_nonzero_raw_commands=sent,
                    injection_stop_elapsed_s=injection_stop, late_preview_samples=late,
                    late_nonzero_preview_count=sum(abs(v['vx'])+abs(v['wz'])>1e-6 for v in late),
                    last_scan=scans[-1] if scans else None,
                    actual_cmd_vel_publishers=[p.node_name for p in node.get_publishers_info_by_topic('/cmd_vel')],
                    actual_command_messages=real,
                    max_abs_wheel_speed=max((abs(v) for w in wheels for v in w),default=None),
                    final_preview=outputs[-1] if outputs else None)
        (args.output/'samples.json').write_text(json.dumps(dict(scans=scans,preview=outputs),indent=2)+'\n')
        (args.output/'result.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2),flush=True)
        node.destroy_node()
        rclpy.shutdown()


if __name__=='__main__':
    main()
