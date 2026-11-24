#!/usr/bin/env python3
"""Observe candidate driver against a PTY and an isolated paused reader.

This exercises middleware failure behavior, not actual Jetson hardware causes.
No base device, robot velocity topic, or motion command is used.
"""
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import tty
import uuid

from lifecycle_msgs.msg import Transition
from lifecycle_msgs.srv import ChangeState
import rclpy

ROOT = Path(__file__).resolve().parents[2]
DRIVER = Path('/tmp/rosdemo_base_cpu_install/rosdemo_base/lib/rosdemo_base/rosdemo_base_driver')
spec = importlib.util.spec_from_file_location('fake_mcu', ROOT / 'tools/check_calibration_gate.py')
fake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)

READER = r'''import sys
import rclpy
from sensor_msgs.msg import JointState
rclpy.init()
n=rclpy.create_node('frozen_reader')
first=[False]
def received(msg):
    if not first[0]:
        first[0]=True
        print('first joint message received',flush=True)
n.create_subscription(JointState,sys.argv[1],received,10)
print('reader ready',flush=True)
try:rclpy.spin(n)
except KeyboardInterrupt:pass
finally:n.destroy_node();rclpy.try_shutdown()
'''


def main():
    if len(sys.argv) != 2:
        raise SystemExit('usage: base_output_pty.py OUTPUT_DIRECTORY')
    if os.environ.get('ROS_DOMAIN_ID') != '226' or os.environ.get('ROS_LOCALHOST_ONLY') != '1':
        raise SystemExit('requires local-only isolated ROS domain 226')
    if not DRIVER.is_file():
        raise SystemExit('isolated candidate driver missing')
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    prefix = '/pty_guard_' + uuid.uuid4().hex
    master, slave = os.openpty()
    tty.setraw(slave)
    device = os.ttyname(slave)
    if not device.startswith('/dev/pts/'):
        raise RuntimeError('refusing non-PTY device')
    mcu = fake.FakeMcu(master)
    mcu.flags = 0x07
    driver = reader = None
    driver_log = (out / 'driver.log').open('w')
    reader_log = (out / 'reader.log').open('w')
    result = {'domain': 226, 'local_only': True, 'device': device,
              'real_devices_used': False, 'robot_cmd_vel_used': False,
              'motion_submitted': False}
    rclpy.init()
    node = rclpy.create_node('pty_driver_observer')

    def spin(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if driver.poll() is not None:
                raise RuntimeError(f'driver exited: {driver.returncode}')
            rclpy.spin_once(node, timeout_sec=.02)

    def transition(identifier):
        client = node.create_client(ChangeState, '/pty_candidate/change_state')
        if not client.wait_for_service(timeout_sec=5):
            raise RuntimeError('lifecycle service unavailable')
        future = client.call_async(ChangeState.Request(transition=Transition(id=identifier)))
        rclpy.spin_until_future_complete(node, future, timeout_sec=5)
        if not future.done() or future.result() is None or not future.result().success:
            raise RuntimeError('lifecycle transition failed')
        node.destroy_client(client)

    error = None
    try:
        reader = subprocess.Popen([sys.executable, '-c', READER, prefix + '/joint_states'],
                                  stdout=reader_log, stderr=subprocess.STDOUT, start_new_session=True)
        driver = subprocess.Popen([
            str(DRIVER), '--ros-args', '-r', '__node:=pty_candidate',
            '-r', 'joint_states:=' + prefix + '/joint_states',
            '-r', 'cmd_vel:=' + prefix + '/unused_cmd',
            '-p', 'transport.device:=' + device, '-p', 'transport.assert_dtr:=false',
            '-p', 'imu.stream_mode:=0', '-p', 'publish_tf:=false'],
            stdout=driver_log, stderr=subprocess.STDOUT, start_new_session=True)
        transition(1)
        transition(3)
        spin(3.0)
        baseline = (out / 'driver.log').read_text(errors='replace')
        result['baseline_synchronized'] = 'USB CDC session synchronized' in baseline
        result['baseline_no_output_fault'] = 'ROS output failed or exceeded' not in baseline
        result['reader_discovered'] = any(
            x.node_name == 'frozen_reader'
            for x in node.get_subscriptions_info_by_topic(prefix + '/joint_states'))
        result['reader_received_before_pause'] = (
            'first joint message received' in (out / 'reader.log').read_text(errors='replace'))
        if not (result['baseline_synchronized'] and result['baseline_no_output_fault'] and
                result['reader_discovered'] and result['reader_received_before_pause'] and
                reader.poll() is None):
            raise RuntimeError('baseline not healthy')
        os.killpg(reader.pid, signal.SIGSTOP)
        result['reader_paused'] = True
        deadline = time.monotonic() + 15.0
        during = ''
        while time.monotonic() < deadline:
            spin(.25)
            during = (out / 'driver.log').read_text(errors='replace')
            if 'ROS output failed or exceeded' in during:
                break
        result['output_timeout_observed'] = 'ROS output failed or exceeded' in during
        result['output_observation'] = next((line for line in during.splitlines()
                                              if 'ROS output observation:' in line), None)
    except Exception as exc:
        error = repr(exc)
    finally:
        # Always unfreeze our synthetic reader before stopping the PTY driver.
        if reader is not None and reader.poll() is None:
            os.killpg(reader.pid, signal.SIGCONT)
        for process in (driver, reader):
            if process is None or process.poll() is not None:
                continue
            os.killpg(process.pid, signal.SIGINT)
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
                error = error or 'isolated child required forced exit'
        mcu.running = False
        mcu.thread.join(timeout=2)
        node.destroy_node()
        rclpy.try_shutdown()
        os.close(slave)
        os.close(master)
        driver_log.close()
        reader_log.close()
    result['error'] = error
    result['virtual_velocity_commands'] = len(mcu.commands)
    result['passed_setup'] = error is None and result.get('reader_paused') is True
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
    if not result['passed_setup']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
