#!/usr/bin/env python3
"""Manually restore saved localization, never Nav2 or motion commands."""
import argparse
import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

BASE = Path('/home/jetson/rosdemo_checkpoints')

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def validate(checkpoint):
    root = Path((BASE / 'active_checkpoint_path.txt').read_text().strip())
    if checkpoint:
        root = Path(checkpoint).expanduser().resolve()
    state = json.loads((root / 'checkpoint.json').read_text())
    manifest = json.loads((root / 'manifest.json').read_text())
    for row in manifest['critical_files']:
        path = Path(row['path'])
        if not path.is_file() or digest(path) != row['sha256']:
            raise RuntimeError(f'Missing or changed saved map/configuration: {path}')
    return root, state

def reject_existing_nodes():
    names = {'ekf_node', 'rosdemo_base_driver', 'c1_supervisor',
             'localization_slam_toolbox_node', 'async_slam_toolbox_node',
             'sync_slam_toolbox_node', 'controller_server', 'bt_navigator'}
    found = []
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name) == os.getpid():
            continue
        try:
            args = [a.decode(errors='replace') for a in (p / 'cmdline').read_bytes().split(b'\0') if a]
        except OSError:
            continue
        if any(Path(a).name in names for a in args[:2]):
            found.append((p.name, args[:2]))
    if found:
        raise RuntimeError(f'Robot nodes already running; refusing duplicates: {found}')

def check_ros_inputs(seconds=3.0, require_empty_velocity=True):
    # Read only: do not publish /cmd_vel or call calibration/reset services.
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import Imu, LaserScan
    from tf2_msgs.msg import TFMessage
    rclpy.init()
    node = Node('checkpoint_resume_verifier')
    counts = {'odom': 0, 'scan': 0, 'imu': 0}
    last = {}; frames = set(); max_wheel = [0.0]
    def receive(name, msg):
        counts[name] += 1
        last[name] = time.monotonic()
        if name == 'odom':
            max_wheel[0] = max(max_wheel[0], abs(msg.twist.twist.linear.x), abs(msg.twist.twist.angular.z))
    def tf_cb(msg):
        for t in msg.transforms:
            frames.add((t.header.frame_id, t.child_frame_id))
    subscriptions = [
        node.create_subscription(Odometry, '/wheel/odometry', lambda m: receive('odom', m), 20),
        node.create_subscription(LaserScan, '/scan', lambda m: receive('scan', m), qos_profile_sensor_data),
        node.create_subscription(Imu, '/imu/data_raw', lambda m: receive('imu', m), qos_profile_sensor_data),
        node.create_subscription(TFMessage, '/tf', tf_cb, 100),
    ]
    try:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.1)
        publishers = node.count_publishers('/cmd_vel')
        result = {'sample_counts': counts, 'actual_cmd_vel_publishers': publishers,
                  'wheel_speed_max': max_wheel[0], 'tf_edges': sorted(frames)}
        if require_empty_velocity and publishers:
            raise RuntimeError(f'Close PC keyboard/Nav2 before resume: {publishers} /cmd_vel publisher(s)')
        return result, last
    finally:
        node.destroy_node()
        rclpy.try_shutdown()

def run(root, state):
    lock = (BASE / 'resume.lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError('A checkpoint resume session is already running')
    reject_existing_nodes()
    for key in ('stm32_device', 'lidar_device'):
        if not Path(state[key]).exists():
            raise RuntimeError(f'Connect the saved USB device: {state[key]}')
    check_ros_inputs(seconds=3)
    log_dir = root / ('resume_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    log_dir.mkdir()
    x, y, yaw = state['last_map_pose_x_y_yaw']
    commands = [
        ['ros2', 'launch', '--noninteractive', 'rosdemo_localization',
         'localized_base_release.launch.py', 'device:=' + state['stm32_device']],
        ['ros2', 'launch', '--noninteractive', 'rosdemo_lidar', 'c1.launch.py',
         'enable_lidar:=true', 'serial_port:=' + state['lidar_device']],
        ['ros2', 'launch', '--noninteractive', 'rosdemo_mapping', 'localization.launch.py',
         'map_file_name:=' + state['map_prefix'], f'initial_x:={x:.12g}',
         f'initial_y:={y:.12g}', f'initial_yaw:={yaw:.12g}'],
    ]
    (log_dir / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    children = []
    def interrupt(_sig, _frame):
        raise KeyboardInterrupt
    old_int = signal.signal(signal.SIGINT, interrupt)
    old_term = signal.signal(signal.SIGTERM, interrupt)
    try:
        for index, (name, command) in enumerate(zip(('base_ekf', 'lidar', 'localization'), commands)):
            stream = (log_dir / (name + '.log')).open('w')
            p = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            children.append((p, stream))
            print(f'Starting {name}; log: {log_dir / (name + ".log")}', flush=True)
            end = time.monotonic() + (15 if index == 0 else 8)
            while time.monotonic() < end:
                if any(c.poll() is not None for c, _ in children):
                    raise RuntimeError(f'{name} or an earlier process exited; inspect logs')
                time.sleep(0.2)
            if index == 0:
                text = (log_dir / 'base_ekf.log').read_text()
                if 'motion gate ready' not in text or '[ERROR]' in text:
                    raise RuntimeError('Base gate not ready; inspect base_ekf.log. No automatic reset/calibration.')
        result, last = check_ros_inputs(seconds=6)
        needed = {('map', 'odom'), ('odom', 'base_footprint')}
        if (min(result['sample_counts'].values()) < 10 or
            any(time.monotonic() - last.get(k, 0) > 0.5 for k in ('odom', 'scan', 'imu')) or
            result['wheel_speed_max'] > 0.005 or not needed.issubset(set(map(tuple, result['tf_edges'])))):
            raise RuntimeError('Telemetry/TF/standstill check failed; inspect logs')
        text = (log_dir / 'base_ekf.log').read_text()
        import re
        samples = [int(v) for v in re.findall(r'R4 IMU_RAW_V2 t=\d+ sample=(\d+)', text)]
        if len(samples) < 2 or samples[-1] <= samples[-2]:
            raise RuntimeError('RAW v2 sample count is not advancing; inspect base log')
        if 'STATUS telemetry timeout' in text or '[ERROR]' in text:
            raise RuntimeError('Base safety error during startup; do not bypass the gate')
        (log_dir / 'startup_check.json').write_text(json.dumps(result, indent=2) + '\n')
        print('READY: saved-map localization only. No Nav2, keyboard, goals or calibration started.', flush=True)
        print('Check PC RViz alignment before continuing. Keep this terminal open; Ctrl+C stops this session.', flush=True)
        while True:
            if any(p.poll() is not None for p, _ in children):
                raise RuntimeError('A managed process exited; stopping this session')
            time.sleep(0.5)
    except KeyboardInterrupt:
        print('Stopping checkpoint session...', flush=True)
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for p, stream in reversed(children):
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
                try:
                    p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGTERM)
                    try:
                        p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(p.pid, signal.SIGKILL)
                        p.wait(timeout=5)
            stream.close()
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
        print('Managed nodes stopped.', flush=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='Offline hashes only; no nodes started')
    mode.add_argument('--same-pose', action='store_true', help='Start only if car is still at saved physical position and heading')
    parser.add_argument('--checkpoint', help='Explicit checkpoint folder')
    args = parser.parse_args()
    root, state = validate(args.checkpoint)
    # Apply the checkpoint's verified transport before initializing any ROS node.
    # Older checkpoints retain their recorded middleware defaults.
    if state.get('dds_profile'):
        profile = Path(state['dds_profile']).resolve()
        if not profile.is_file():
            raise RuntimeError(f'Missing saved DDS profile: {profile}')
        os.environ['FASTRTPS_DEFAULT_PROFILES_FILE'] = str(profile)
        os.environ.pop('FASTDDS_DEFAULT_PROFILES_FILE', None)
        print('DDS profile:', profile)
    print('Checkpoint:', root)
    print('Saved map:', state['map_prefix'])
    print('Saved map pose (m,m,rad):', state['last_map_pose_x_y_yaw'])
    if args.check:
        print('PASS: saved map and critical configuration hashes match. No processes started.')
        return
    run(root, state)

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('STOP:', exc, file=sys.stderr)
        sys.exit(1)
