#!/usr/bin/env python3
# Copyright 2026 Yang
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Publish zero wheel angles for standalone model inspection."""

import rclpy
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import JointState


WHEEL_JOINTS = [
    "left_front_wheel_joint",
    "left_rear_wheel_joint",
    "right_front_wheel_joint",
    "right_rear_wheel_joint",
]


class ZeroJointStatePublisher(Node):
    """Supply stationary wheel transforms when no hardware driver is running."""

    def __init__(self) -> None:
        super().__init__("rosdemo_zero_joint_state_publisher")
        self.publisher = self.create_publisher(JointState, "/joint_states", 10)
        self.timer = self.create_timer(0.1, self.publish_zero_positions)

    def publish_zero_positions(self) -> None:
        """Publish all wheel joints at their zero angle."""
        message = JointState()
        message.header.stamp = self.get_clock().now().to_msg()
        message.name = WHEEL_JOINTS
        message.position = [0.0] * len(WHEEL_JOINTS)
        self.publisher.publish(message)


def main() -> None:
    """Run the standalone zero-position publisher."""
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = ZeroJointStatePublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
