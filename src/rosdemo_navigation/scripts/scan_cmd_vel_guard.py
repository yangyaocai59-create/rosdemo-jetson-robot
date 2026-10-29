#!/usr/bin/env python3
"""Fail-closed velocity gate driven by fresh LaserScan messages.

The gate publishes a zero command until a fresh scan and an input command are
available. It never creates a command from scan data and does not clear any
base safety latch.
"""
import math
import signal
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan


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
        self.last_command = Twist()
        self.last_command_receive = None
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

    def scan_callback(self, _msg):
        self.last_scan_receive = time.monotonic()

    def command_callback(self, msg):
        self.last_command = msg
        self.last_command_receive = time.monotonic()

    def publish_command(self):
        now = time.monotonic()
        fresh_scan = (self.last_scan_receive is not None and
                      now - self.last_scan_receive <= self.scan_timeout_s)
        fresh_command = (self.last_command_receive is not None and
                         now - self.last_command_receive <= 0.25)
        if fresh_scan and fresh_command:
            self.publisher.publish(self.last_command)
        else:
            self.publisher.publish(Twist())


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
            node.destroy_node()
            rclpy.try_shutdown()


if __name__ == '__main__':
    main()
