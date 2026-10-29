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

"""Conservative terminal keyboard publisher for the rosDemo base."""

import math
import os
import select
import signal
import sys
import termios
import time
import tty

from geometry_msgs.msg import Twist
import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions


HELP = """
rosDemo safe keyboard teleop

  u    i    o        forward-left / forward / forward-right
  j    k    l        rotate-left / STOP / rotate-right
  m    ,    .        reverse-right / reverse / reverse-left

SPACE or any unsupported key: STOP
CTRL-C: publish zero and exit

Motion is refreshed at 20 Hz only while key-repeat remains active.
No movement key for 180 ms forces zero velocity.
"""

MOVE_BINDINGS = {
    "i": (1.0, 0.0),
    ",": (-1.0, 0.0),
    "j": (0.0, 1.0),
    "l": (0.0, -1.0),
    "u": (1.0, 1.0),
    "o": (1.0, -1.0),
    "m": (-1.0, -1.0),
    ".": (-1.0, 1.0),
}


class SafeKeyboardTeleop(Node):
    """Publish bounded Twist commands with a short keyboard watchdog."""

    def __init__(self) -> None:
        super().__init__("rosdemo_safe_keyboard_teleop")
        self.linear_speed = float(
            self.declare_parameter("linear_speed_m_s", 0.04).value
        )
        self.angular_speed = float(
            self.declare_parameter("angular_speed_rad_s", 0.38).value
        )
        self.publish_rate = float(
            self.declare_parameter("publish_rate_hz", 20.0).value
        )
        self.key_timeout = float(
            self.declare_parameter("key_timeout_s", 0.18).value
        )
        self._validate_parameters()

        self.publisher = self.create_publisher(Twist, "cmd_vel", 1)
        self.input_fd = sys.stdin.fileno()
        self._escape_state = None
        self.linear = 0.0
        self.angular = 0.0
        self.last_motion_key = 0.0
        self.watchdog_clock = Clock(clock_type=ClockType.STEADY_TIME)
        self.timer = self.create_timer(
            1.0 / self.publish_rate, self._tick, clock=self.watchdog_clock
        )

    def _validate_parameters(self) -> None:
        values = (
            self.linear_speed,
            self.angular_speed,
            self.publish_rate,
            self.key_timeout,
        )
        if not all(math.isfinite(value) for value in values):
            raise ValueError("keyboard parameters must be finite")
        if not 0.0 < self.linear_speed <= 0.20:
            raise ValueError("linear_speed_m_s must be in (0, 0.20]")
        if not 0.0 < self.angular_speed <= 1.50:
            raise ValueError("angular_speed_rad_s must be in (0, 1.50]")
        if not 10.0 <= self.publish_rate <= 50.0:
            raise ValueError("publish_rate_hz must be in [10, 50]")
        period = 1.0 / self.publish_rate
        if not period < self.key_timeout < 0.20:
            raise ValueError(
                "key_timeout_s must exceed one publish period and remain below 0.20"
            )

    def handle_key(self, key: str) -> None:
        """Update the bounded command or stop for an unsupported key."""
        binding = MOVE_BINDINGS.get(key)
        if binding is None:
            self.stop()
            return
        self.linear = binding[0] * self.linear_speed
        self.angular = binding[1] * self.angular_speed
        self.last_motion_key = time.monotonic()

    def stop(self) -> None:
        """Latch a zero command until another movement key arrives."""
        self.linear = 0.0
        self.angular = 0.0
        self.last_motion_key = 0.0

    def handle_input(self, keys: str) -> None:
        """Consume one bounded batch; STOP takes priority over queued repeat keys."""
        must_stop = self._escape_state is not None
        movement = None
        for key in keys:
            if key == "\x03":
                self.stop()
                raise KeyboardInterrupt
            if key == "\x1b":
                self._escape_state = "escape"
                must_stop = True
            elif self._escape_state == "escape":
                self._escape_state = {"[": "csi", "O": "ss3"}.get(key)
                must_stop = True
            elif self._escape_state is not None:
                if "@" <= key <= "~":
                    self._escape_state = None
                must_stop = True
            elif key not in MOVE_BINDINGS:
                must_stop = True
            else:
                movement = key
        if must_stop:
            self.stop()
        elif movement is not None:
            self.handle_key(movement)

    def _tick(self) -> None:
        # TextIOWrapper.read(1) can hide pending characters from select(); use
        # the descriptor directly. Read once so floods cannot starve the timer.
        if select.select([self.input_fd], [], [], 0.0)[0]:
            data = os.read(self.input_fd, 256)
            if not data:
                self.stop()
                raise EOFError("keyboard terminal closed")
            self.handle_input(data.decode("ascii", errors="replace"))

        if (
            self.last_motion_key > 0.0
            and time.monotonic() - self.last_motion_key >= self.key_timeout
        ):
            self.stop()
        self.publish_current()

    def publish_current(self) -> None:
        """Publish the current planar command with all unused axes zero."""
        message = Twist()
        message.linear.x = self.linear
        message.angular.z = self.angular
        self.publisher.publish(message)

    def publish_final_stop(self) -> None:
        """Best-effort zero publications before process exit."""
        self.timer.cancel()
        self.stop()
        for _ in range(3):
            self.publish_current()
            rclpy.spin_once(self, timeout_sec=0.02)


def main() -> None:
    """Run the interactive terminal teleop node."""
    if not sys.stdin.isatty():
        raise RuntimeError("safe keyboard teleop requires an interactive terminal")

    original_settings = termios.tcgetattr(sys.stdin)
    original_sigterm = signal.getsignal(signal.SIGTERM)
    node = None
    # Keep the ROS context alive until the final zero commands are published.
    # With rclpy's default SIGINT handler, the context is already invalid by
    # the time the KeyboardInterrupt cleanup path runs.

    def request_shutdown(signum, frame):
        raise KeyboardInterrupt

    try:
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        signal.signal(signal.SIGTERM, request_shutdown)
        node = SafeKeyboardTeleop()
        tty.setcbreak(sys.stdin.fileno())
        print(HELP)
        print(
            f"speed={node.linear_speed:.2f} m/s, "
            f"turn={node.angular_speed:.2f} rad/s"
        )
        rclpy.spin(node)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        try:
            try:
                if node is not None and rclpy.ok():
                    node.publish_final_stop()
            finally:
                if node is not None:
                    node.destroy_node()
                if rclpy.ok():
                    rclpy.shutdown()
        finally:
            signal.signal(signal.SIGTERM, original_sigterm)
            termios.tcsetattr(sys.stdin, termios.TCSANOW, original_settings)


if __name__ == "__main__":
    main()
