#!/usr/bin/env python3
"""Fail-closed velocity gate driven by fresh LaserScan messages.

The gate publishes a zero command until a fresh scan and an input command are
available. It never creates a command from scan data and does not clear any
base safety latch.
"""
import math
import queue
import signal
import threading
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan


class TransitionRecorder:
    """Best-effort bounded logging off the velocity callback thread.

    Records are observational: publishing a ROS zero is not proof of receipt
    by the base or physical standstill. A full queue drops records rather than
    holding the guard; the next delivered record exposes the drop count.
    """
    def __init__(self, logger, capacity=32):
        self.logger = logger
        self.events = queue.Queue(maxsize=capacity)
        self.stop_event = threading.Event()
        self.dropped = 0
        self.previous = None
        self.thread = threading.Thread(target=self._run, daemon=True,
                                       name='scan-guard-diagnostics')
        self.thread.start()

    def observe(self, scan_fresh, command_fresh, scan_age, command_age, now, scan_reason):
        state = (scan_fresh, command_fresh, scan_reason)
        if state == self.previous:
            return
        self.previous = state
        message = (f'SCAN_GUARD_STATE monotonic_s={now:.6f} '
                   f'scan_fresh={str(scan_fresh).lower()} '
                   f'command_fresh={str(command_fresh).lower()} '
                   f'scan_age_s={scan_age if scan_age is not None else "none"} '
                   f'command_age_s={command_age if command_age is not None else "none"} '
                   f'scan_reason={scan_reason} '
                   f'output={"input" if scan_fresh and command_fresh else "zero"} '
                   f'dropped_transitions={self.dropped} '
                   '(local publish only; not physical stop confirmation)')
        try:
            self.events.put_nowait(message)
            self.dropped = 0
        except queue.Full:
            self.dropped += 1

    def _run(self):
        while not self.stop_event.is_set() or not self.events.empty():
            try:
                message = self.events.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self.logger.info(message)
            except Exception:
                # ROS may already be shutting down. Never affect control.
                pass

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=0.2)


class ScanCmdVelGuard(Node):
    def __init__(self):
        super().__init__('scan_cmd_vel_guard')
        self.declare_parameter('input_topic', '/navigation/cmd_vel_collision')
        self.declare_parameter('output_topic', '/navigation/cmd_vel_preview')
        self.declare_parameter('scan_topic', '/scan')
        self.declare_parameter('scan_timeout_s', 0.35)
        self.input_topic = self.get_parameter('input_topic').value
        self.output_topic = self.get_parameter('output_topic').value
        self.scan_timeout_s = float(self.get_parameter('scan_timeout_s').value)
        if not math.isfinite(self.scan_timeout_s) or self.scan_timeout_s <= 0:
            raise ValueError('scan_timeout_s must be finite and positive')
        self.last_scan_receive = None
        self.last_scan_stamp_ns = None
        self.last_valid_scan_stamp_ns = None
        self.scan_reason = 'no_scan'
        self.last_command = Twist()
        self.last_command_receive = None
        self.recorder = TransitionRecorder(self.get_logger())
        self.scan_sub = self.create_subscription(
            LaserScan, self.get_parameter('scan_topic').value,
            self.scan_callback, qos_profile_sensor_data)
        self.command_sub = self.create_subscription(
            Twist, self.input_topic, self.command_callback, 10)
        self.publisher = self.create_publisher(Twist, self.output_topic, 10)
        self.timer = self.create_timer(0.05, self.publish_command)
        self.get_logger().info(
            f'Fail-closed scan guard: {self.input_topic} -> {self.output_topic}, '
            f'timeout {self.scan_timeout_s:.3f}s')

    def scan_callback(self, msg):
        now_ns = self.get_clock().now().nanoseconds
        stamp = msg.header.stamp
        stamp_ns = stamp.sec * 1_000_000_000 + stamp.nanosec
        valid_range = (math.isfinite(msg.range_min) and math.isfinite(msg.range_max) and
                       0 <= msg.range_min < msg.range_max and
                       any(math.isfinite(r) and msg.range_min <= r <= msg.range_max
                           for r in msg.ranges))
        reason = None
        if not msg.header.frame_id or not valid_range:
            reason = 'invalid_scan'
        elif stamp.sec < 0 or not 0 <= stamp.nanosec < 1_000_000_000 or stamp_ns == 0:
            reason = 'invalid_stamp'
        elif self.last_valid_scan_stamp_ns is not None and stamp_ns <= self.last_valid_scan_stamp_ns:
            reason = 'stamp_not_increasing'
        elif not -0.5 <= (now_ns - stamp_ns) / 1e9 <= self.scan_timeout_s:
            reason = 'source_time_stale'
        if reason is not None:
            # Fail closed immediately, even if a prior good message was recent.
            self.last_scan_receive = None
            self.last_scan_stamp_ns = None
            self.scan_reason = reason
            return
        self.last_scan_receive = time.monotonic()
        self.last_scan_stamp_ns = stamp_ns
        self.last_valid_scan_stamp_ns = stamp_ns
        self.scan_reason = 'fresh'

    def command_callback(self, msg):
        self.last_command = msg
        self.last_command_receive = time.monotonic()

    def publish_command(self):
        now = time.monotonic()
        now_ns = self.get_clock().now().nanoseconds
        fresh_scan = (self.last_scan_receive is not None and
                      0 <= now - self.last_scan_receive <= self.scan_timeout_s and
                      self.last_scan_stamp_ns is not None and
                      -0.5 <= (now_ns - self.last_scan_stamp_ns) / 1e9 <= self.scan_timeout_s)
        fresh_command = (self.last_command_receive is not None and
                         now - self.last_command_receive <= 0.25)
        if fresh_scan and fresh_command:
            self.publisher.publish(self.last_command)
        else:
            self.publisher.publish(Twist())
        # Record only after publishing; diagnostics never decide the command.
        try:
            self.recorder.observe(
                fresh_scan, fresh_command,
                round(now - self.last_scan_receive, 6) if self.last_scan_receive is not None else None,
                round(now - self.last_command_receive, 6) if self.last_command_receive is not None else None,
                now, self.scan_reason if self.last_scan_receive is None else
                ('fresh' if fresh_scan else 'scan_expired'))
        except Exception:
            # A diagnostics failure must not terminate future guard callbacks.
            pass


def main():
    rclpy.init()
    node = ScanCmdVelGuard()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        # The terminal and launch may both deliver SIGINT. Let cleanup finish
        # rather than interrupting destroy_node() with the second signal.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        # SIGINT may have already invalidated the ROS context. Publishing
        # after that point raises RCLError and obscures the shutdown logs.
        try:
            if rclpy.ok():
                node.publisher.publish(Twist())
        finally:
            node.recorder.close()
            node.destroy_node()
            rclpy.try_shutdown()


if __name__ == '__main__':
    main()
