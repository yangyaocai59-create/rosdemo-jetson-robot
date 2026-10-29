#!/usr/bin/env python3
"""Live scan obstruction/clearance check with disconnected velocity output.

The operator confirms placement/removal with files in the evidence directory.
No /cmd_vel publisher is created. Physical wheels must remain stationary.
"""
import argparse
import json
import math
import signal
import time
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from rcl_interfaces.srv import GetParameters
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan
from tf2_ros import Buffer, TransformListener


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output/'result.json').exists():
        raise RuntimeError('Choose a new evidence directory')
    rclpy.init()
    node = rclpy.create_node('temporary_obstacle_preview_probe')
    buffer = Buffer()
    listener = TransformListener(buffer, node)
    start = time.monotonic()
    phase = 'precheck'
    latest = {}
    samples = []
    events = []
    max_wheel = 0.0
    real_messages = 0
    publisher = None
    log = (args.output/'samples.jsonl').open('w', buffering=1)

    def save_event(kind, **values):
        event = dict(elapsed=time.monotonic()-start, kind=kind, **values)
        events.append(event)
        (args.output/'events.json').write_text(json.dumps(events, indent=2)+'\n')
        (args.output/'state.json').write_text(json.dumps(event, indent=2)+'\n')
        print(json.dumps(event), flush=True)

    def wheels(msg):
        nonlocal max_wheel
        if len(msg.velocity) != 4 or not all(math.isfinite(v) for v in msg.velocity):
            latest['wheel_error'] = 'Invalid four-wheel feedback'
        else:
            max_wheel = max(max_wheel, *(abs(v) for v in msg.velocity))
        latest['wheels'] = (time.monotonic(), list(msg.velocity))

    def scan(msg):
        now = time.monotonic()
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec*1e-9
        points = None
        try:
            tf = buffer.lookup_transform('base_footprint', msg.header.frame_id, rclpy.time.Time())
            q = tf.transform.rotation
            yaw = math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))
            tx, ty = tf.transform.translation.x, tf.transform.translation.y
            points = 0
            for i, distance in enumerate(msg.ranges):
                if not math.isfinite(distance) or not msg.range_min <= distance <= msg.range_max:
                    continue
                angle = msg.angle_min + i*msg.angle_increment + yaw
                x, y = tx+distance*math.cos(angle), ty+distance*math.sin(angle)
                if -.28 < x < .30 and -.23 < y < .23:
                    points += 1
        except Exception:
            pass
        latest['scan'] = (now, node.get_clock().now().nanoseconds*1e-9-stamp, points)

    def output(msg):
        latest['output'] = (time.monotonic(), msg.linear.x, msg.angular.z)
        row = dict(elapsed=time.monotonic()-start, phase=phase,
                   vx=msg.linear.x, wz=msg.angular.z,
                   stop_zone_points=latest.get('scan', (None, None, None))[2])
        samples.append(row)
        log.write(json.dumps(row)+'\n')

    def real(_):
        nonlocal real_messages
        real_messages += 1

    subs = [node.create_subscription(JointState, '/joint_states', wheels, qos_profile_sensor_data),
            node.create_subscription(LaserScan, '/scan', scan, qos_profile_sensor_data),
            node.create_subscription(Twist, '/navigation/cmd_vel_preview', output, 10),
            node.create_subscription(Twist, '/cmd_vel', real, 10)]

    def check(sensors=True):
        assert not node.get_publishers_info_by_topic('/cmd_vel'), 'Real /cmd_vel publisher appeared'
        assert not node.get_publishers_info_by_topic('/relocalization/cmd_vel_disabled'), 'Isolated base input has a publisher'
        assert not latest.get('wheel_error'), latest.get('wheel_error')
        assert max_wheel < 1e-6, 'Unexpected wheel motion'
        assert real_messages == 0, 'Actual velocity message observed'
        if sensors:
            now = time.monotonic()
            assert now-latest['wheels'][0] < .3, 'Wheel feedback stale'
            received, source_age, points = latest['scan']
            assert now-received < .35 and -.1 <= source_age < .35, 'Scan stale'
            assert points is not None, 'Laser-to-base TF unavailable'

    result = dict(passed=False, scope='live_scan_isolated_velocity_obstruction_and_clearance',
                  physical_motion_tested=False, pedestrian_tested=False)
    try:
        client = node.create_client(GetParameters, '/collision_monitor/get_parameters')
        assert client.wait_for_service(timeout_sec=15), 'CollisionMonitor unavailable'
        request = GetParameters.Request()
        request.names = ['cmd_vel_in_topic', 'cmd_vel_out_topic', 'PolygonStop.points', 'PolygonStop.max_points']
        future = client.call_async(request)
        rclpy.spin_until_future_complete(node, future, timeout_sec=5)
        assert future.done() and future.result(), 'Cannot inspect CollisionMonitor'
        values = future.result().values
        assert values[0].string_value == '/navigation/cmd_vel_smoothed'
        assert values[1].string_value == '/navigation/cmd_vel_collision'
        assert list(values[2].double_array_value) == [.3, .23, .3, -.23, -.28, -.23, -.28, .23], 'Stop polygon changed'
        assert values[3].integer_value == 2
        until = time.monotonic()+12
        while time.monotonic() < until and not ('wheels' in latest and 'scan' in latest and latest['scan'][2] is not None):
            rclpy.spin_once(node, timeout_sec=.05)
        check()
        assert latest['scan'][2] <= 2, 'Stop zone already occupied; inspect before placement'
        assert not node.get_publishers_info_by_topic('/navigation/cmd_vel_raw'), 'Another velocity producer exists'
        assert not any(e.node_name == 'rosdemo_base_driver' for e in node.get_subscriptions_info_by_topic('/navigation/cmd_vel_preview'))
        publisher = node.create_publisher(Twist, '/navigation/cmd_vel_raw', 10)
        phase = 'baseline'
        phase_start = time.monotonic()
        next_publish = 0.0
        stable_since = None
        deadline = phase_start+12
        while time.monotonic() < start+600:
            rclpy.spin_once(node, timeout_sec=.01)
            now = time.monotonic()
            check()
            if now >= next_publish:
                msg = Twist()
                msg.linear.x = .15
                publisher.publish(msg)
                next_publish = now+.05
            last = latest.get('output')
            fresh = last is not None and now-last[0] < .2
            blocked = fresh and abs(last[1])+abs(last[2]) < 1e-6 and latest['scan'][2] > 2
            flowing = fresh and .12 <= last[1] <= .150001 and abs(last[2]) < 1e-6 and latest['scan'][2] <= 2
            expected = blocked if phase == 'obstacle' else flowing
            if phase in ('baseline', 'obstacle', 'clearance'):
                stable_since = (stable_since or now) if expected else None
                if stable_since is not None and now-stable_since >= 2:
                    if phase == 'baseline':
                        save_event('baseline_verified', vx=last[1], stop_zone_points=latest['scan'][2])
                        phase = 'await_placement'
                        deadline = now+240
                    elif phase == 'obstacle':
                        save_event('obstacle_stop_verified', vx=last[1], stop_zone_points=latest['scan'][2], confirmation_to_stable_s=now-phase_start)
                        phase = 'await_removal'
                        deadline = now+240
                    else:
                        save_event('clearance_resume_verified', vx=last[1], stop_zone_points=latest['scan'][2], confirmation_to_stable_s=now-phase_start)
                        result['passed'] = True
                        break
                    stable_since = None
            if phase == 'await_placement' and (args.output/'placement_confirmed.json').is_file():
                phase, phase_start, deadline, stable_since = 'obstacle', now, now+15, None
                save_event('placement_confirmed')
            if phase == 'await_removal' and (args.output/'removal_confirmed.json').is_file():
                phase, phase_start, deadline, stable_since = 'clearance', now, now+15, None
                save_event('removal_confirmed')
            if now > deadline:
                raise RuntimeError('Phase timed out: '+phase)
        if not result['passed']:
            raise RuntimeError('Maximum total preview duration reached')
    except Exception as exc:
        result['error'] = str(exc)
        save_event('failed', error=str(exc), phase=phase)
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if publisher is not None and rclpy.ok():
            until = time.monotonic()+1.5
            while time.monotonic() < until:
                publisher.publish(Twist())
                rclpy.spin_once(node, timeout_sec=.05)
        result.update(elapsed_s=time.monotonic()-start, events=events,
                      max_abs_wheel_rad_s=max_wheel, actual_cmd_vel_messages=real_messages,
                      real_publishers=[e.node_name for e in node.get_publishers_info_by_topic('/cmd_vel')],
                      final_preview=list(latest['output'][1:]) if 'output' in latest else None)
        (args.output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        log.close()
        print(json.dumps(result, indent=2), flush=True)
        node.destroy_node()
        rclpy.try_shutdown()
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
