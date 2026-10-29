#!/usr/bin/env python3
"""Exercise the installed driver against a PTY; never open an STM32 device."""

import argparse
import binascii
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import threading
import time
import tty

from geometry_msgs.msg import Twist
from lifecycle_msgs.msg import Transition
from lifecycle_msgs.srv import ChangeState
import rclpy


def frame(kind, sequence, payload=b""):
    body = struct.pack("<BBHH", 1, kind, sequence, len(payload)) + payload
    return b"\xa5\x5a" + body + struct.pack("<H", binascii.crc_hqx(body, 0xffff))


class FakeMcu:
    def __init__(self, master):
        self.master = master
        self.flags = 0x05
        self.running = True
        self.commands = []
        self.sequence = 0
        self.buffer = bytearray()
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self.run, daemon=True)
        os.set_blocking(master, False)
        self.thread.start()

    def send(self, kind, payload, sequence=None):
        self.sequence = (self.sequence + 1) & 0xffff
        os.write(self.master, frame(kind, self.sequence if sequence is None else sequence, payload))

    def run(self):
        next_imu = next_status = next_wheel = time.monotonic()
        while self.running:
            try:
                self.buffer.extend(os.read(self.master, 4096))
            except BlockingIOError:
                pass
            while len(self.buffer) >= 10:
                index = self.buffer.find(b"\xa5\x5a")
                if index < 0:
                    self.buffer.clear()
                    break
                del self.buffer[:index]
                if len(self.buffer) < 10:
                    break
                version, kind, sequence, length = struct.unpack_from("<BBHH", self.buffer, 2)
                size = length + 10
                if len(self.buffer) < size:
                    break
                packet = bytes(self.buffer[:size])
                del self.buffer[:size]
                if version != 1 or binascii.crc_hqx(packet[2:-2], 0xffff) != struct.unpack_from("<H", packet, size - 2)[0]:
                    continue
                if kind not in (1, 2, 3, 4, 5):
                    continue
                if kind == 1:
                    vx, wz = struct.unpack_from("<hh", packet, 8)
                    self.commands.append({"received": time.monotonic() - self.started, "vx_mm_s": vx, "wz_mrad_s": wz})
                self.send(0x80, bytes([kind, 0, 1, 0]), sequence)
            now = time.monotonic()
            timestamp = int((now - self.started) * 1000)
            if now >= next_status:
                payload = bytearray(52)
                struct.pack_into("<I", payload, 0, timestamp)
                payload[18] = 1
                struct.pack_into("<H", payload, 22, 0x0150)
                self.send(0x81, payload)
                next_status = now + .05
            if now >= next_wheel:
                payload = bytearray(52)
                struct.pack_into("<I", payload, 0, timestamp)
                self.send(0x82, payload)
                next_wheel = now + .05
            if now >= next_imu:
                payload = bytearray(46)
                struct.pack_into("<II", payload, 0, timestamp, timestamp // 10)
                struct.pack_into("<i", payload, 16, 9807)
                payload[44], payload[45] = 2, self.flags
                self.send(0x84, payload)
                next_imu = now + .01
            time.sleep(.001)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get("ROS_DOMAIN_ID") != "174":
        parser.error("run this isolated test with ROS_DOMAIN_ID=174")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    master, slave = os.openpty()
    tty.setraw(slave)
    device = os.ttyname(slave)
    assert device.startswith("/dev/pts/")
    mcu = FakeMcu(master)
    executable = Path(__file__).resolve().parents[1] / "install/rosdemo_base/lib/rosdemo_base/rosdemo_base_driver"
    log = args.output.with_suffix(".log").open("w")
    process = subprocess.Popen([
        str(executable), "--ros-args", "-r", "__node:=calibration_gate_test_driver",
        "-r", "cmd_vel:=/calibration_gate_test/cmd_vel",
        "-p", "transport.device:=" + device, "-p", "transport.assert_dtr:=false",
        "-p", "command.require_calibrated_imu:=true", "-p", "publish_tf:=false"],
        stdout=log, stderr=subprocess.STDOUT)
    rclpy.init()
    node = rclpy.create_node("calibration_gate_test")
    publisher = node.create_publisher(Twist, "/calibration_gate_test/cmd_vel", 1)
    checks = {}

    def spin(duration, command=None):
        end, next_command = time.monotonic() + duration, 0
        while time.monotonic() < end:
            if process.poll() is not None:
                raise RuntimeError("test driver exited")
            if command is not None and time.monotonic() >= next_command:
                msg = Twist()
                msg.linear.x = float(command)
                publisher.publish(msg)
                next_command = time.monotonic() + .05
            rclpy.spin_once(node, timeout_sec=.01)

    def transition(identifier):
        client = node.create_client(ChangeState, "/calibration_gate_test_driver/change_state")
        if not client.wait_for_service(timeout_sec=5):
            raise RuntimeError("lifecycle service unavailable")
        future = client.call_async(ChangeState.Request(transition=Transition(id=identifier)))
        rclpy.spin_until_future_complete(node, future, timeout_sec=5)
        if not future.done() or not future.result().success:
            raise RuntimeError("lifecycle transition failed")

    error = None
    try:
        transition(1)
        transition(3)
        spin(1)
        before = len(mcu.commands)
        spin(1.5, .04)
        checks["uncalibrated_0x05_blocks_nonzero_usb_commands"] = len(mcu.commands) == before
        mcu.flags = 0x07
        spin(.7)
        checks["becoming_ready_does_not_replay_old_command"] = len(mcu.commands) == before
        spin(.7, .04)
        checks["fresh_command_after_calibration_reaches_virtual_usb"] = len(mcu.commands) > before
        spin(.3, 0)
        mcu.flags = 0x05
        spin(.4)
        before = len(mcu.commands)
        spin(.7, .04)
        checks["loss_of_calibrated_bias_blocks_commands"] = len(mcu.commands) == before
        mcu.flags = 0x07
        spin(.3)
        spin(.7, .04)
        checks["bias_recovery_does_not_release_safety_latch"] = len(mcu.commands) == before
        spin(.2, 0)
    except Exception as exc:
        error = repr(exc)
    finally:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        mcu.running = False
        mcu.thread.join(timeout=2)
        node.destroy_node()
        rclpy.shutdown()
        os.close(slave)
        os.close(master)
        log.close()
    report = {"ros_domain_id": 174, "device": device, "real_stm32_used": False,
              "checks": checks, "virtual_usb_velocity_commands": mcu.commands,
              "driver_exit_code": process.returncode, "error": error,
              "passed": error is None and len(checks) == 5 and all(checks.values())}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
