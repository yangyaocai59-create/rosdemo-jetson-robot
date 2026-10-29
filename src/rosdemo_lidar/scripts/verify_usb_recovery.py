#!/usr/bin/env python3
"""One bounded, physical USB cycle using the installed supervisor (no vehicle)."""

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan

from rosdemo_lidar.recovery import valid_scan
from rosdemo_lidar.evidence import compare_scans, scan_digest


ROOT = Path('/home/yang/Project/ros2_ws')
PORT = '/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0'
EXPECTED_SN = 'DE8CE18DC2E699D7C89792F4242F416F'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--static-only', action='store_true',
                        help='No USB handling: collect 60 fresh scans and >=30 field-matched pairs')
    options = parser.parse_args()
    max_wall = 30 if options.static_only else 180
    if not (os.environ.get('ROS_DOMAIN_ID') == '97'
            and os.environ.get('ROS_LOCALHOST_ONLY') == '1'
            and os.environ.get('RMW_IMPLEMENTATION') == 'rmw_fastrtps_cpp'):
        raise RuntimeError('Require localhost Fast DDS domain 97')
    if not os.access(PORT, os.R_OK | os.W_OK):
        raise RuntimeError('Exact C1 port missing/inaccessible')
    output = Path(tempfile.mkdtemp(
        prefix='c1_static_forwarding_' if options.static_only else 'c1_auto_recovery_',
        dir=ROOT / 'log'))
    report = dict(state='RUNNING', stage='STARTING', result='PENDING', errors=[],
                  scope=('Static forwarding only; no USB recovery claim' if options.static_only
                         else 'One physical USB cycle with installed opt-in supervisor'),
                  motion_started=False, slam_started=False, navigation_started=False,
                  mounting_tf_published=False, firmware_modified=False,
                  official_driver_modified=False, port=PORT, max_wall_seconds=max_wall,
                  minimum_paired_samples_per_phase=30,
                  events=[], observed_driver_pids=[])
    frames, diagnostics, raw_hashes, forwarded_hashes = [], [], {}, {}
    current_diag = {}
    process = None
    node = None
    interrupted = False
    start = time.monotonic()
    stage_start = start
    unplug_time = None
    replug_time = None
    first_source = None
    last_source = None

    def save():
        report['wall_elapsed_s'] = time.monotonic() - start
        (output / 'report.json').write_text(json.dumps(
            report, indent=2, ensure_ascii=False, allow_nan=False) + '\n')

    def stage(name):
        nonlocal stage_start
        stage_start = time.monotonic()
        report['stage'] = name
        report['events'].append(dict(stage=name, monotonic_s=stage_start))
        save()
        print('STAGE=' + name + ' REPORT=' + str(output / 'report.json'), flush=True)

    def interrupt(signum, frame):
        nonlocal interrupted
        interrupted = True

    def source(msg):
        return msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec

    def on_raw(msg):
        raw_hashes[source(msg)] = scan_digest(msg)

    def on_scan(msg):
        nonlocal last_source, first_source
        stamp = source(msg)
        now = time.monotonic()
        ros_now = node.get_clock().now().nanoseconds
        good = (valid_scan(msg, 'laser') and -0.1 <= (ros_now - stamp) / 1e9 <= 0.5
                and (last_source is None or stamp > last_source))
        frames.append(dict(stamp_ns=stamp, receive_monotonic_s=now,
                           source_age_s=(ros_now - stamp)/1e9,
                           valid=good, stage=report['stage']))
        forwarded_hashes[stamp] = scan_digest(msg)
        if not good:
            raise RuntimeError('invalid/stale/non-increasing forwarded scan')
        if first_source is None:
            first_source = stamp
        last_source = stamp

    def on_diagnostic(msg):
        nonlocal current_diag
        for status in msg.status:
            if status.name != '/lidar_test/c1_supervisor/c1':
                continue
            current_diag = {v.key: v.value for v in status.values}
            # Humble maps uint8 to a one-byte bytes value.
            current_diag['level'] = (status.level[0] if isinstance(status.level, bytes)
                                     else int(status.level))
            current_diag['message'] = status.message
            current_diag['receive_monotonic_s'] = time.monotonic()
            diagnostics.append(dict(current_diag))
            pid = current_diag.get('driver_pid', 'None')
            if pid != 'None' and int(pid) not in report['observed_driver_pids']:
                report['observed_driver_pids'].append(int(pid))

    def frame_summary(rows):
        duration = rows[-1]['receive_monotonic_s'] - rows[0]['receive_monotonic_s']
        return dict(fresh_frames=len(rows), observed_hz=(len(rows)-1)/duration,
                    first_stamp_ns=rows[0]['stamp_ns'], last_stamp_ns=rows[-1]['stamp_ns'])

    signal.signal(signal.SIGINT, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    log = (output / 'supervisor_driver.log').open('w')
    try:
        rclpy.init()
        node = Node('c1_auto_recovery_observer')
        node.create_subscription(LaserScan, '/lidar_test/scan', on_scan, qos_profile_sensor_data)
        node.create_subscription(LaserScan, '/lidar_test/_c1_raw_scan', on_raw, qos_profile_sensor_data)
        node.create_subscription(DiagnosticArray, '/lidar_test/diagnostics', on_diagnostic, 10)
        env = dict(os.environ, ROS_LOG_DIR=str(output / 'ros'))
        command = [str(ROOT / 'install/rosdemo_lidar/lib/rosdemo_lidar/c1_supervisor'),
                   '--ros-args', '-r', '__ns:=/lidar_test',
                   '-p', 'serial_port:=' + PORT, '-p', 'scan_topic:=/lidar_test/scan',
                   '-p', 'diagnostics_topic:=/lidar_test/diagnostics', '-p', 'use_sim_time:=false']
        process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT)
        report['supervisor_pid'] = process.pid
        report['initial_resolved_port'] = os.path.realpath(PORT)
        stage('STARTING')
        while time.monotonic() - start < max_wall:
            if interrupted:
                raise RuntimeError('test interrupted')
            if process.poll() is not None:
                raise RuntimeError('supervisor exited before acceptance; inspect log')
            rclpy.spin_once(node, timeout_sec=0.05)
            now = time.monotonic()
            present = os.path.exists(PORT)
            healthy = current_diag.get('healthy') == 'True' and current_diag.get('level') == 0
            if report['stage'] == 'STARTING':
                rows = [r for r in frames if r['receive_monotonic_s'] >= start + 2]
                stamps = {r['stamp_ns'] for r in rows}
                paired = compare_scans(raw_hashes, {
                    s: digest for s, digest in forwarded_hashes.items() if s in stamps})
                if paired['mismatched_stamps']:
                    raise RuntimeError('baseline source fields changed')
                if len(rows) >= 60 and healthy and paired['passed']:
                    report['baseline'] = frame_summary(rows)
                    report['baseline']['driver_pid'] = int(current_diag['driver_pid'])
                    report['baseline']['generation'] = int(current_diag['generation'])
                    report['baseline']['field_comparison'] = paired
                    if options.static_only:
                        motion = {topic: node.count_publishers(topic) for topic in
                                  ('/cmd_vel', '/cmd_vel_raw', '/sim/cmd_vel')}
                        if any(motion.values()):
                            raise RuntimeError('unexpected motion publisher in isolated domain')
                        report['motion_publishers'] = motion
                        stage('STATIC_FORWARDING_VERIFIED')
                        break
                    stage('WAIT_UNPLUG')
                elif now - start > 20:
                    raise RuntimeError('baseline did not become healthy in 20s')
            elif report['stage'] == 'WAIT_UNPLUG' and not present:
                unplug_time = now
                report['usb_absence'] = dict(observed_monotonic_s=now, real_port_absent=True)
                stage('VERIFY_NO_FLOW')
            elif report['stage'] == 'VERIFY_NO_FLOW':
                if present:
                    raise RuntimeError('replugged before no-flow observation finished')
                if now - unplug_time >= 3:
                    tail = [r for r in frames if r['receive_monotonic_s'] >= unplug_time+1]
                    unhealthy = [d for d in diagnostics if d['receive_monotonic_s'] >= unplug_time
                                 and d.get('healthy') == 'False' and d.get('level') != 0]
                    if tail or not unhealthy:
                        raise RuntimeError('missing no-flow or unhealthy evidence')
                    report['unplug'] = dict(callbacks_after_1s_drain=len(tail),
                                            quiet_seconds=now-unplug_time-1,
                                            diagnostic_unhealthy=True)
                    stage('WAIT_REPLUG')
            elif report['stage'] == 'WAIT_REPLUG' and present:
                replug_time = now
                report['replug'] = dict(observed_monotonic_s=now,
                                        source_floor_ns=node.get_clock().now().nanoseconds,
                                        resolved_port=os.path.realpath(PORT))
                stage('VERIFY_AUTO_RECOVERY')
            elif report['stage'] == 'VERIFY_AUTO_RECOVERY':
                floor = report['replug']['source_floor_ns']
                rows = [r for r in frames if r['receive_monotonic_s'] >= replug_time
                        and r['stamp_ns'] >= floor]
                stamps = {r['stamp_ns'] for r in rows}
                paired = compare_scans(raw_hashes, {
                    s: digest for s, digest in forwarded_hashes.items() if s in stamps})
                if paired['mismatched_stamps']:
                    raise RuntimeError('recovered source fields changed')
                if len(rows) >= 60 and healthy and paired['passed']:
                    pid = int(current_diag['driver_pid'])
                    generation = int(current_diag['generation'])
                    if (pid == report['baseline']['driver_pid']
                            or generation <= report['baseline']['generation']
                            or current_diag.get('last_driver_exit_code') != '0'
                            or current_diag.get('forced_stops') != '0'):
                        raise RuntimeError('no clean single-owner generation change')
                    report['recovery'] = frame_summary(rows)
                    report['recovery']['field_comparison'] = paired
                    report['recovery'].update(driver_pid=pid, generation=generation,
                                              same_supervisor_pid=True,
                                              explicit_test_restart_performed=False,
                                              healthy=True, forced_stops=0,
                                              recovery_seconds=now-replug_time)
                    motion = {topic: node.count_publishers(topic) for topic in
                              ('/cmd_vel', '/cmd_vel_raw', '/sim/cmd_vel')}
                    if any(motion.values()):
                        raise RuntimeError('unexpected motion publisher in isolated domain')
                    report['motion_publishers'] = motion
                    stage('RECOVERED')
                    break
                if now - replug_time > 20:
                    raise RuntimeError('no healthy auto-recovery within 20s')
        else:
            raise RuntimeError(str(max_wall) + 's wall-time bound reached')
    except Exception as exc:
        report['errors'].append(str(exc))
    finally:
        if process is not None:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
                report['errors'].append('supervisor needed forced cleanup')
            report['supervisor_exit_code'] = process.returncode
            if process.returncode != 0:
                report['errors'].append('supervisor exit was not zero')
        log.close()
        if node is not None:
            for _ in range(5):
                rclpy.spin_once(node, timeout_sec=0.05)
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        text = (output / 'supervisor_driver.log').read_text()
        serials = re.findall(r'SLLidar S/N: ([0-9A-F]+)', text)
        report['device_serial_observations'] = serials
        if len(serials) < (1 if options.static_only else 2) or any(sn != EXPECTED_SN for sn in serials):
            report['errors'].append('missing same-device serial evidence for both starts')
        if '[ERROR]' in text or 'Traceback' in text:
            report['errors'].append('runtime error logged')
        comparison = compare_scans(raw_hashes, forwarded_hashes)
        report['field_comparison'] = comparison
        if not comparison['passed']:
            report['errors'].append('insufficient paired fields or actual source-field mismatch')
        (output / 'payload_hashes.json').write_text(json.dumps(dict(
            raw=raw_hashes, forwarded=forwarded_hashes), indent=2) + '\n')
        alive = []
        for pid in report['observed_driver_pids']:
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except ProcessLookupError:
                pass
        report['remaining_owned_driver_pids'] = alive
        if alive:
            report['errors'].append('owned driver PID remains after supervisor cleanup')
        (output / 'frame_observations.json').write_text(json.dumps(frames, indent=2) + '\n')
        (output / 'diagnostics.json').write_text(json.dumps(diagnostics, indent=2) + '\n')
        report['state'] = 'CLOSED'
        report['result'] = ('FAIL' if report['errors'] else (
            'PASS_STATIC_FIELD_PRESERVING_FORWARDING_NOT_USB_ACCEPTANCE' if options.static_only else
            'PASS_ONE_USB_CYCLE_AUTOMATIC_SCAN_RECOVERY_NOT_WHOLE_ROBOT_ACCEPTANCE'))
        save()
        print('RESULT=' + report['result'] + ' REPORT=' + str(output / 'report.json'), flush=True)
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
