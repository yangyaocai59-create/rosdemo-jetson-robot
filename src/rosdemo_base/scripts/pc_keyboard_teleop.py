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
"""PC desktop hold-to-drive control; no terminal key-repeat dependency."""

import math
import os
import signal
import sys
import time


BINDINGS = {
    'u': (1, 1), 'i': (1, 0), 'o': (1, -1),
    'j': (0, 1), 'l': (0, -1),
    'm': (-1, -1), ',': (-1, 0), '.': (-1, 1),
    'up': (1, 0), 'down': (-1, 0),
    'left': (0, 1), 'right': (0, -1),
}
STOP_KEYS = {'k', 'space', 'escape'}
ZERO = (0.0, 0.0)


class HoldController:
    """Require released keys after every focus, health or scheduling inhibit."""

    def __init__(self, linear=0.06, angular=0.20):
        if not math.isfinite(linear) or not 0 < linear <= 0.20:
            raise ValueError('linear_speed_m_s must be in (0, 0.20]')
        if not math.isfinite(angular) or not 0 < angular <= 1.50:
            raise ValueError('angular_speed_rad_s must be in (0, 1.50]')
        self.linear = linear
        self.angular = angular
        self.rearm_required = True
        self.reason = 'Release movement keys to enable'
        self.last_sample = None

    def inhibit(self, reason):
        self.rearm_required = True
        self.reason = reason

    def sample(self, pressed, focused, healthy, now, health_reason='Waiting for robot'):
        """Read physical held state, independent of OS character repeat events."""
        if self.last_sample is not None and now - self.last_sample > 0.15:
            self.inhibit('Input loop delayed: release keys')
        self.last_sample = now
        movement = set(pressed) & BINDINGS.keys()
        if not focused:
            self.inhibit('Window not focused')
            return ZERO
        if not healthy:
            self.inhibit(health_reason)
            return ZERO
        if set(pressed) & STOP_KEYS:
            self.inhibit('STOP: release all movement keys')
            return ZERO
        if self.rearm_required:
            if not movement:
                self.rearm_required = False
                self.reason = 'Ready - hold a movement key'
            return ZERO
        commands = {BINDINGS[key] for key in movement}
        if len(commands) > 1:
            self.inhibit('Multiple directions: release keys')
            return ZERO
        if not commands:
            self.reason = 'Stopped - hold a movement key'
            return ZERO
        vx, wz = commands.pop()
        self.reason = 'MOVING - release key to stop'
        return vx * self.linear, wz * self.angular


class PublishClock:
    """Maintain a 20 Hz heartbeat without drifting to the GUI polling rate."""

    def __init__(self):
        self.deadline = None
        self.previous = ZERO

    def due(self, now, command):
        changed = command != self.previous
        if not changed and self.deadline is not None and now < self.deadline:
            return False
        if changed or self.deadline is None:
            self.deadline = now + 0.05
        else:
            self.deadline += 0.05
            if self.deadline <= now:
                self.deadline = now + 0.05
        self.previous = command
        return True


def main():
    # A mistaken invocation in a Jetson/SSH terminal must not create a publisher.
    if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        print('请在 PC 桌面本地终端运行此程序，不要在 Jetson / SSH 终端运行。',
              file=sys.stderr)
        return 1

    os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')
    try:
        import pygame
        import rclpy
        from diagnostic_msgs.msg import DiagnosticArray
        from geometry_msgs.msg import Twist
        from rclpy.node import Node
        from rclpy.qos import QoSProfile, qos_profile_sensor_data
        from rclpy.signals import SignalHandlerOptions
    except ImportError as error:
        print(f'{error}\n在 PC 安装 python3-pygame，并 source /opt/ros/humble/setup.bash。',
              file=sys.stderr)
        return 1

    node = None
    publisher = None
    original_handlers = {sig: signal.getsignal(sig) for sig in
                         (signal.SIGINT, signal.SIGTERM)}

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    try:
        pygame.display.init()
        pygame.font.init()
        screen = pygame.display.set_mode((640, 440))
        pygame.display.set_caption('rosDemo PC keyboard - hold to drive')
        pygame.key.set_repeat()  # Physical held state is used instead.
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        for sig in original_handlers:
            signal.signal(sig, interrupted)
        node = Node('rosdemo_pc_keyboard_teleop')
        linear = float(node.declare_parameter('linear_speed_m_s', 0.06).value)
        angular = float(node.declare_parameter('angular_speed_rad_s', 0.20).value)
        control = HoldController(linear, angular)
        publisher = node.create_publisher(Twist, '/cmd_vel', QoSProfile(depth=1))
        command_topic = publisher.topic_name  # Includes explicit ROS remapping.
        health = {'last': float('-inf'), 'ok': False, 'reason': 'Waiting for robot'}

        def diagnostics(message):
            for status in message.status:
                if status.name != 'rosdemo_base/chassis':
                    continue
                values = {value.key: value.value for value in status.values}
                health['last'] = time.monotonic()
                health['ok'] = (
                    values.get('runtime_state') in ('1', '2') and
                    values.get('runtime_fault') == '0' and
                    values.get('controller_fault') == '0')
                health['reason'] = ('Robot ready' if health['ok'] else
                                    'Robot fault - check chassis before clearing')

        # Best-effort diagnostic reads do not add a reliable slow reader.
        subscription = node.create_subscription(
            DiagnosticArray, '/diagnostics', diagnostics, qos_profile_sensor_data)

        def publish(command):
            message = Twist()
            message.linear.x, message.angular.z = command
            publisher.publish(message)

        keys = {pygame.key.key_code(name): name for name in BINDINGS}
        keys.update({pygame.K_k: 'k', pygame.K_SPACE: 'space',
                     pygame.K_ESCAPE: 'escape'})
        font = pygame.font.Font(None, 27)
        large = pygame.font.Font(None, 36)
        clock = pygame.time.Clock()
        started = time.monotonic()
        publish_clock = PublishClock()
        next_graph = started
        base_discovered = False
        previous = ZERO
        running = True
        print('Click the control window. Hold i / arrows; release to stop.')
        print('k / SPACE: stop. ESC / close / Ctrl+C: stop and exit.')

        while running and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.0)
            now = time.monotonic()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.WINDOWFOCUSLOST:
                    control.inhibit('Window lost focus: release keys')
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key not in keys or event.key in (pygame.K_k, pygame.K_SPACE):
                        control.inhibit('STOP: release all movement keys')
            if not running:
                break
            if now >= next_graph:
                endpoints = node.get_publishers_info_by_topic(command_topic)
                if len(endpoints) > 1 or any(
                        endpoint.node_name != node.get_name() for endpoint in endpoints):
                    raise RuntimeError(
                        'Another /cmd_vel publisher is active. '
                        'Close the old keyboard/controller before using this window.')
                base_discovered = any(
                    endpoint.node_name == 'rosdemo_base_driver' for endpoint in
                    node.get_subscriptions_info_by_topic(command_topic))
                next_graph = now + 0.5

            state = pygame.key.get_pressed()
            pressed = {name for key, name in keys.items() if state[key]}
            focused = pygame.key.get_focused()
            now = time.monotonic()
            health_fresh = now - health['last'] <= 2.5
            healthy = base_discovered and health_fresh and health['ok'] and now - started >= 2
            reason = ('Connecting to robot' if now - started < 2 else
                      'Waiting for base driver' if not base_discovered else
                      'Robot telemetry stale' if not health_fresh else health['reason'])
            command = control.sample(pressed, focused, healthy, now, reason)
            # Changes, especially releases/focus losses, do not wait for the heartbeat.
            if publish_clock.due(now, command):
                publish(command)
                if command != previous:
                    node.get_logger().info(
                        f'command vx={command[0]:.3f} m/s wz={command[1]:.3f} rad/s')
                previous = command

            screen.fill((28, 33, 40))
            color = (65, 210, 120) if command != ZERO else (235, 180, 70)
            screen.blit(font.render(control.reason[:58], True, color), (20, 18))
            screen.blit(font.render(
                f'Linear {linear:.2f} m/s    Turn {angular:.2f} rad/s    ROS domain '
                f'{os.environ.get("ROS_DOMAIN_ID", "0")}', True, (215, 225, 235)), (20, 66))
            for row, labels in enumerate((('u', 'i', 'o'), ('j', 'k', 'l'), ('m', ',', '.'))):
                for col, label in enumerate(labels):
                    rect = pygame.Rect(175 + col * 95, 112 + row * 70, 80, 55)
                    fill = (35, 125, 80) if label in pressed else (55, 65, 80)
                    pygame.draw.rect(screen, fill, rect, border_radius=8)
                    screen.blit(large.render(label.upper(), True, (245, 245, 245)),
                                (rect.x + 30, rect.y + 12))
            for y, text in ((337, 'Hold i / UP: forward    , / DOWN: reverse'),
                            (367, 'j / LEFT: turn left       l / RIGHT: turn right'),
                            (397, 'Release: STOP    k / SPACE: STOP    ESC: exit')):
                screen.blit(font.render(text, True, (215, 225, 235)), (35, y))
            pygame.display.flip()
            clock.tick(50)
        # Retain a reference until shutdown; rclpy owns the subscription callback.
        del subscription
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception as error:
        print(f'遥控已停止：{error}', file=sys.stderr)
        return 1
    finally:
        try:
            if publisher is not None and rclpy.ok():
                for _ in range(3):
                    publisher.publish(Twist())
                    rclpy.spin_once(node, timeout_sec=0.0)
                    time.sleep(0.02)
        finally:
            if node is not None:
                node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()
            pygame.quit()
            for sig, handler in original_handlers.items():
                signal.signal(sig, handler)


if __name__ == '__main__':
    raise SystemExit(main())
