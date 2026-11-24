#!/usr/bin/env python3
"""Inject one delayed publish only into the candidate on a virtual PTY."""
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import tty

from lifecycle_msgs.msg import Transition
from lifecycle_msgs.srv import ChangeState
import rclpy

ROOT = Path(__file__).resolve().parents[2]
DRIVER = Path('/tmp/rosdemo_base_thread_install/rosdemo_base/lib/rosdemo_base/rosdemo_base_driver')
SHIM = Path('/tmp/rosdemo_rcl_stall_injection.so')
GDB_DRIVER = Path('/tmp/rosdemo_base_debug_overlay/rosdemo_base/lib/rosdemo_base/rosdemo_base_driver')
GDB_STALL_SHIM = Path('/tmp/rosdemo_rcl_stall_3s.so')
GDB_PTRACER_SHIM = Path('/tmp/rosdemo_allow_test_ptracer.so')
spec = importlib.util.spec_from_file_location('fake_mcu', ROOT / 'tools/check_calibration_gate.py')
fake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fake)


class LossAwareFakeMcu(fake.FakeMcu):
    """Count synthetic PTY backpressure while GDB freezes the test process."""

    def __init__(self, master):
        self.backpressure_drops = 0
        super().__init__(master)

    def send(self, kind, payload, sequence=None):
        try:
            super().send(kind, payload, sequence)
        except BlockingIOError:
            # A suspended test driver cannot drain the PTY. This is recorded,
            # never treated as a live-device or fault-cause observation.
            self.backpressure_drops += 1


def main():
    if len(sys.argv) != 2:
        raise SystemExit('usage: base_output_injection.py OUTPUT_DIRECTORY')
    if os.environ.get('ROS_DOMAIN_ID') != '226' or os.environ.get('ROS_LOCALHOST_ONLY') != '1':
        raise SystemExit('requires local-only isolated ROS domain 226')
    gdb_check = os.environ.get('ROSDEMO_PTY_GDB_CHECK') == '1'
    driver_path = GDB_DRIVER if gdb_check else DRIVER
    shims = [GDB_STALL_SHIM, GDB_PTRACER_SHIM] if gdb_check else [SHIM]
    if not driver_path.is_file() or not all(shim.is_file() for shim in shims):
        raise SystemExit('isolated candidate or test shim missing')
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    master, slave = os.openpty()
    tty.setraw(slave)
    device = os.ttyname(slave)
    if not device.startswith('/dev/pts/'):
        raise RuntimeError('refusing non-PTY device')
    mcu = LossAwareFakeMcu(master)
    mcu.flags = 0x07
    result = {'domain': 226, 'local_only': True, 'device': device,
              'real_devices_used': False, 'robot_cmd_vel_used': False,
              'motion_submitted': False}
    driver = None
    log = (out / 'driver.log').open('w')
    rclpy.init()
    node = rclpy.create_node('pty_injection_observer')

    def transition(identifier):
        client = node.create_client(ChangeState, '/pty_injection_driver/change_state')
        if not client.wait_for_service(timeout_sec=5):
            raise RuntimeError('lifecycle service unavailable')
        future = client.call_async(ChangeState.Request(transition=Transition(id=identifier)))
        rclpy.spin_until_future_complete(node, future, timeout_sec=5)
        if not future.done() or future.result() is None or not future.result().success:
            raise RuntimeError('lifecycle transition failed')
        node.destroy_client(client)

    error = None
    try:
        env = dict(os.environ, LD_PRELOAD=':'.join(map(str, shims)))
        if gdb_check:
            env['ROSDEMO_TEST_PTRACER_PID'] = str(os.getpid())
        driver = subprocess.Popen([
            str(driver_path), '--ros-args', '-r', '__node:=pty_injection_driver',
            '-r', 'cmd_vel:=/pty_injection/unused_cmd',
            '-r', 'imu/data_raw:=/pty_injection/imu',
            '-p', 'transport.device:=' + device, '-p', 'transport.assert_dtr:=false',
            '-p', 'imu.stream_mode:=0', '-p', 'publish_tf:=false'],
            env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        transition(1)
        transition(3)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=.02)
            if driver.poll() is not None:
                raise RuntimeError(f'driver exited: {driver.returncode}')
            text = (out / 'driver.log').read_text(errors='replace')
            if 'ROS output observation:' in text:
                break
        markers = ('TEST_ONLY: injected stall into virtual IMU publish',
                   'TEST_ONLY: injected 800ms stall into virtual IMU publish')
        injection_at = next((text.find(marker) for marker in markers if marker in text), -1)
        result['injection_seen'] = injection_at >= 0
        result['stop_seen'] = 'motion gate issued STOP' in text
        result['latched'] = 'motion inhibited for this USB session' in text
        stop_at = text.find('motion gate issued STOP', injection_at)
        error_at = text.find('ROS output failed or exceeded', injection_at)
        result['stop_before_fault_log'] = 0 <= injection_at < stop_at < error_at
        result['observation'] = next((line for line in text.splitlines()
                                      if 'ROS output observation:' in line), None)
        result['imu_stage_seen'] = bool(result['observation'] and
                                         'telemetry_stage=13' in result['observation'])
        result['cpu_clock_seen'] = bool(result['observation'] and
                                         'worker_cpu_available=1' in result['observation'])
        match = re.search(r'running_ms=([0-9.]+).*worker_cpu_ms=([0-9.]+)',
                          result['observation'] or '')
        result['mostly_off_cpu'] = bool(match and float(match.group(1)) >= 290 and
                                        float(match.group(2)) < float(match.group(1)) / 2)
        if gdb_check:
            if not result['stop_before_fault_log']:
                raise RuntimeError('refusing gdb: STOP was not logged before the fault')
            with (out / 'gdb.txt').open('w') as trace:
                capture = subprocess.run(
                    ['gdb', '-n', '--batch', '-p', str(driver.pid), '-ex',
                     'set pagination off', '-ex', 'info threads', '-ex',
                     'thread apply all bt 12', '-ex', 'detach'],
                    stdout=trace, stderr=subprocess.STDOUT, timeout=8, check=False)
            backtrace = (out / 'gdb.txt').read_text(errors='replace')
            result['gdb_exit_code'] = capture.returncode
            result['gdb_worker_seen'] = 'ros_output' in backtrace
            result['gdb_injection_frame_seen'] = 'rcl_publish' in backtrace
            result['gdb_check'] = True
        thread_states = []
        for task in (Path('/proc') / str(driver.pid) / 'task').iterdir():
            try:
                if (task / 'comm').read_text().strip() == 'ros_output':
                    thread_states.append({'tid': int(task.name),
                                          'wchan': (task / 'wchan').read_text().strip()})
            except OSError:
                continue
        result['worker_threads_at_observation'] = thread_states
    except Exception as exc:
        error = repr(exc)
    finally:
        if driver is not None and driver.poll() is None:
            os.killpg(driver.pid, signal.SIGINT)
            try:
                driver.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(driver.pid, signal.SIGKILL)
                driver.wait(timeout=3)
                error = error or 'isolated child required forced exit'
        mcu.running = False
        mcu.thread.join(timeout=2)
        result['virtual_mcu_thread_stopped'] = not mcu.thread.is_alive()
        result['virtual_pty_backpressure_drops'] = mcu.backpressure_drops
        node.destroy_node()
        rclpy.try_shutdown()
        os.close(slave)
        os.close(master)
        log.close()
    result['error'] = error
    result['virtual_velocity_commands'] = len(mcu.commands)
    result['passed'] = error is None and all(result.get(k) is True for k in
        ('injection_seen', 'stop_seen', 'latched', 'stop_before_fault_log',
         'imu_stage_seen', 'cpu_clock_seen', 'mostly_off_cpu'))
    if gdb_check:
        result['passed'] = result['passed'] and result.get('gdb_exit_code') == 0 and all(
            result.get(k) is True for k in ('gdb_worker_seen', 'gdb_injection_frame_seen'))
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
    if not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
