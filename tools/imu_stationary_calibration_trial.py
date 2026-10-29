#!/usr/bin/env python3
"""One explicitly authorized IMU calibration, followed by stationary windows.

Requires --execute-once and a new evidence directory. Uses the existing guarded
Trigger service exactly once. Does not publish velocity or clear faults.
"""
import argparse
import json
import math
from pathlib import Path
import statistics
import time

import rclpy
from rclpy.qos import QoSProfile, ReliabilityPolicy
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, JointState
from std_srvs.srv import Trigger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--execute-once', action='store_true')
    args = parser.parse_args()
    if not args.execute_once:
        parser.error('Explicit user authorization and --execute-once are required')
    args.out.mkdir(parents=True, exist_ok=False)
    state = {'calibration_calls': 0, 'motion_commands_sent': False,
             'firmware_modified': False, 'target_abs_deg_min': 1.0,
             'stages': {}, 'events': [], 'physical_stationary_confirmed': True,
             'flash_persistence_independently_verified': False}

    def save():
        target = args.out/'result.json'
        temp = args.out/'result.tmp'
        temp.write_text(json.dumps(state, indent=2)+'\n')
        temp.replace(target)

    save()
    rclpy.init()
    node = rclpy.create_node('imu_stationary_calibration_trial')
    start = time.monotonic()
    phase = 'discovery'
    samples = {}
    diagnostics = {}
    stream = (args.out/'samples.jsonl').open('w')
    qos = QoSProfile(depth=200, reliability=ReliabilityPolicy.BEST_EFFORT)

    def event(kind, **values):
        state['events'].append(dict(elapsed_s=time.monotonic()-start, event=kind, **values))
        save()
        print(json.dumps(state['events'][-1]), flush=True)

    def record(topic, values):
        row = dict(topic=topic, phase=phase, received_s=time.monotonic()-start, **values)
        samples.setdefault(phase, {}).setdefault(topic, []).append(row)
        stream.write(json.dumps(row)+'\n')

    def stamp(msg):
        return msg.header.stamp.sec + msg.header.stamp.nanosec*1e-9

    def imu(msg):
        record('imu', dict(stamp=stamp(msg), wz=msg.angular_velocity.z,
                          acceleration=[msg.linear_acceleration.x, msg.linear_acceleration.y,
                                        msg.linear_acceleration.z]))

    def odom(msg):
        q, p = msg.pose.pose.orientation, msg.pose.pose.position
        yaw = math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))
        record('odom', dict(stamp=stamp(msg), yaw=yaw, xy=[p.x, p.y]))

    def wheel(msg):
        record('wheel', dict(stamp=stamp(msg), position=list(msg.position), velocity=list(msg.velocity)))

    def diagnostic(msg):
        for item in msg.status:
            values = {v.key: v.value for v in item.values}
            diagnostics[item.name] = values
            record('diagnostic', dict(name=item.name, values=values))

    def command(msg):
        record('cmd_vel', dict(vx=msg.linear.x, wz=msg.angular.z))

    subscriptions = [node.create_subscription(Imu, '/imu/data_raw', imu, qos),
                     node.create_subscription(Odometry, '/odom', odom, qos),
                     node.create_subscription(JointState, '/joint_states', wheel, qos),
                     node.create_subscription(DiagnosticArray, '/diagnostics', diagnostic, 20),
                     node.create_subscription(Twist, '/cmd_vel', command, qos)]

    def collect(name, seconds):
        nonlocal phase
        phase = name
        event('window_started', phase=name, seconds=seconds)
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=.02)
        stream.flush()

    def summarize(name):
        data = samples.get(name, {})
        imus, odoms, wheels = (data.get(k, []) for k in ('imu', 'odom', 'wheel'))
        assert len(imus) > 20 and len(odoms) > 10 and wheels, 'Insufficient sensor input'
        gyro_span = imus[-1]['stamp']-imus[0]['stamp']
        yaw_span = odoms[-1]['stamp']-odoms[0]['stamp']
        integral = sum((a['wz']+b['wz'])/2*(b['stamp']-a['stamp'])
                       for a, b in zip(imus, imus[1:]))
        yaw_delta = sum(math.remainder(b['yaw']-a['yaw'], 2*math.pi)
                        for a, b in zip(odoms, odoms[1:]))
        stationary = all(v == 0 for row in wheels for v in row['velocity'])
        counts_stable = all(row['position'] == wheels[0]['position'] for row in wheels)
        changes = [d['values'] for d in data.get('diagnostic', [])
                   if d['name'] == 'rosdemo_base/chassis']
        faults = any(d.get('runtime_fault') != '0' or d.get('controller_fault') != '0'
                     or d.get('health_fault_latched') != 'false' or d.get('estop_latched') != 'false'
                     for d in changes)
        temps = [int(d['values']['temperature_millidegrees_c'])/1000
                 for d in data.get('diagnostic', []) if d['name'] == 'rosdemo_base/imu']
        source_gaps = [b['stamp']-a['stamp'] for a, b in zip(imus, imus[1:])]
        finite = all(math.isfinite(row['wz']) for row in imus)
        gyro_rate, odom_rate = math.degrees(integral)/gyro_span*60, math.degrees(yaw_delta)/yaw_span*60
        result = dict(samples_imu=len(imus), samples_odom=len(odoms), source_span_s=gyro_span,
            mean_gz_rad_s=statistics.mean(row['wz'] for row in imus),
            gyro_integral_deg=math.degrees(integral), odom_yaw_delta_deg=math.degrees(yaw_delta),
            gyro_yaw_rate_deg_min=gyro_rate, odom_yaw_rate_deg_min=odom_rate,
            imu_source_hz=(len(imus)-1)/gyro_span, max_imu_source_gap_s=max(source_gaps),
            nonincreasing_imu_stamps=sum(g <= 0 for g in source_gaps),
            wheels_zero=stationary, wheel_positions_unchanged=counts_stable,
            odom_max_position_offset_m=max(math.dist(row['xy'], odoms[0]['xy']) for row in odoms),
            no_chassis_faults=bool(changes) and not faults, command_count=len(data.get('cmd_vel', [])),
            temperature_range_c=[min(temps), max(temps)] if temps else None)
        result['pass'] = bool(abs(gyro_rate) <= 1 and abs(odom_rate) <= 1 and stationary and
                              counts_stable and not faults and changes and finite and
                              not data.get('cmd_vel') and all(g > 0 for g in source_gaps) and
                              90 <= result['imu_source_hz'] <= 110)
        state['stages'][name] = result
        save()
        event('window_completed', phase=name, summary=result)
        return result

    try:
        collect('discovery', 3)
        collect('baseline', 10)
        before = summarize('baseline')
        assert before['wheels_zero'] and before['wheel_positions_unchanged'] and before['no_chassis_faults']
        assert not node.get_publishers_info_by_topic('/cmd_vel'), 'Teleop publisher still present'
        imu_status = diagnostics.get('rosdemo_base/imu', {})
        chassis = diagnostics.get('rosdemo_base/chassis', {})
        assert imu_status.get('state') == '2' and imu_status.get('valid') == 'true'
        assert chassis.get('runtime_state_name') == 'IDLE'
        client = node.create_client(Trigger, '/rosdemo_base_driver/calibrate_imu')
        assert client.wait_for_service(timeout_sec=3)
        phase = 'calibration'
        state['calibration_calls'] = 1
        event('one_calibration_call_issued')  # Persist before sending, never retry this call.
        future = client.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(node, future, timeout_sec=12)
        assert future.done() and future.exception() is None, 'Calibration reply missing; do not retry'
        response = future.result()
        state['service_response'] = dict(success=response.success, message=response.message)
        save()
        assert response.success, response.message
        collect('settle', 2)
        imu_status = diagnostics.get('rosdemo_base/imu', {})
        assert imu_status.get('gyro_bias_valid') == 'true'
        assert imu_status.get('calibration_active') == 'false'
        assert imu_status.get('calibration_result_valid') == 'true'
        assert imu_status.get('calibration_last_success') == 'true'
        collect('post_1', 60)
        first = summarize('post_1')
        if first['pass']:
            collect('post_2', 60)
            second = summarize('post_2')
            state['stationary_trial_pass'] = bool(second['pass'])
        else:
            state['stationary_trial_pass'] = False
            state['second_window_skipped'] = 'First post-calibration window did not meet target'
        event('trial_finished', passed=state['stationary_trial_pass'])
    except BaseException as error:
        state['error'] = str(error)
        state['stationary_trial_pass'] = False
        save()
        raise
    finally:
        stream.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
