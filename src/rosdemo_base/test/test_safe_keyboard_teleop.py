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

"""Offline keyboard regression tests using pseudoterminals, without a ROS graph."""

import importlib.util
import os
from pathlib import Path
import signal
import sys
import termios
from types import SimpleNamespace
import tty
from unittest.mock import Mock

import pytest


SCRIPT = Path(__file__).parents[1] / 'scripts' / 'safe_keyboard_teleop.py'
SPEC = importlib.util.spec_from_file_location('safe_keyboard_teleop', SCRIPT)
teleop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(teleop)


@pytest.fixture
def keyboard():
    """Provide real terminal input with a captured publisher and no hardware."""
    master, slave = os.openpty()
    tty.setraw(slave)
    node = teleop.SafeKeyboardTeleop.__new__(teleop.SafeKeyboardTeleop)
    node.linear_speed = 0.04
    node.angular_speed = 0.38
    node.publish_rate = 20.0
    node.key_timeout = 0.18
    node.input_fd = slave
    node._escape_state = None
    node.linear = 0.0
    node.angular = 0.0
    node.last_motion_key = 0.0
    node.publisher = SimpleNamespace(publish=Mock())
    node.timer = SimpleNamespace(cancel=Mock())
    node.destroy_node = Mock()
    try:
        yield node, master, slave
    finally:
        os.close(master)
        os.close(slave)


def test_reads_all_keys_already_buffered(keyboard):
    """Consume multiple queued keys in one tick instead of hiding text buffers."""
    node, master, _ = keyboard
    os.write(master, b'ij')
    node._tick()
    message = node.publisher.publish.call_args[0][0]
    assert message.linear.x == 0.0
    assert message.angular.z == 0.38


@pytest.mark.parametrize('keys', [b'iki', b'i i', b'iXi', b'i\x1b[Ai'])
def test_stop_beats_motion_in_the_same_batch(keyboard, keys):
    """Never let queued repeat keys undo a stop during the same input batch."""
    node, master, _ = keyboard
    os.write(master, keys)
    node._tick()
    assert node.linear == 0.0
    assert node.angular == 0.0


def test_split_escape_sequence_cannot_trigger_reverse(keyboard):
    """Discard escape sequence terminators that happen to be movement keys."""
    node, master, _ = keyboard
    os.write(master, b'\x1b[')
    node._tick()
    os.write(master, b'1m')
    node._tick()
    assert node.linear == 0.0
    os.write(master, b'i')
    node._tick()
    assert node.linear == 0.04


def test_timeout_uses_monotonic_time(keyboard, monkeypatch):
    """Stop at the keyboard deadline independently of ROS or simulation time."""
    node, _, _ = keyboard
    monkeypatch.setattr(teleop.time, 'monotonic', lambda: 10.0)
    node.handle_key('i')
    monkeypatch.setattr(teleop.time, 'monotonic', lambda: 10.19)
    node._tick()
    assert node.linear == 0.0
    assert node.publisher.publish.call_args[0][0].linear.x == 0.0


def test_eof_stops_and_exits_instead_of_spinning(keyboard, monkeypatch):
    """A closed terminal must exit the callback rather than loop on EOF."""
    node, _, _ = keyboard
    node.handle_key('i')
    monkeypatch.setattr(teleop.select, 'select', lambda *args: ([node.input_fd], [], []))
    monkeypatch.setattr(teleop.os, 'read', lambda *args: b'')
    with pytest.raises(EOFError):
        node._tick()
    assert node.linear == 0.0


def test_input_flood_is_bounded(keyboard, monkeypatch):
    """Read once per timer callback even while input remains continuously ready."""
    node, _, _ = keyboard
    reader = Mock(return_value=b'i' * 256)
    monkeypatch.setattr(teleop.select, 'select', lambda *args: ([node.input_fd], [], []))
    monkeypatch.setattr(teleop.os, 'read', reader)
    node._tick()
    reader.assert_called_once_with(node.input_fd, 256)
    node.publisher.publish.assert_called_once()


def test_final_stop_cancels_input_timer(keyboard, monkeypatch):
    """Do not process more movement input while publishing final stop commands."""
    node, _, _ = keyboard
    node.handle_key('i')
    monkeypatch.setattr(teleop.rclpy, 'spin_once', Mock())
    node.publish_final_stop()
    node.timer.cancel.assert_called_once()
    assert node.publisher.publish.call_count == 3
    assert all(call.args[0].linear.x == 0.0 for call in node.publisher.publish.call_args_list)


@pytest.mark.parametrize('stop_fails', [False, True])
def test_main_restores_terminal_after_sigterm(keyboard, monkeypatch, stop_fails):
    """SIGTERM follows shutdown cleanup and terminal restoration survives errors."""
    node, _, slave = keyboard
    original_settings = termios.tcgetattr(slave)
    original_handler = signal.getsignal(signal.SIGTERM)
    with os.fdopen(os.dup(slave), 'r') as stream:
        monkeypatch.setattr(sys, 'stdin', stream)
        monkeypatch.setattr(teleop, 'SafeKeyboardTeleop', lambda: node)
        monkeypatch.setattr(teleop.rclpy, 'init', Mock())
        monkeypatch.setattr(teleop.rclpy, 'ok', lambda: True)
        monkeypatch.setattr(teleop.rclpy, 'shutdown', Mock())
        monkeypatch.setattr(teleop.rclpy, 'spin_once', Mock())
        monkeypatch.setattr(teleop.rclpy, 'spin', lambda _: os.kill(os.getpid(), signal.SIGTERM))
        if stop_fails:
            node.publish_final_stop = Mock(side_effect=RuntimeError('publisher closed'))
            with pytest.raises(RuntimeError, match='publisher closed'):
                teleop.main()
        else:
            teleop.main()
            assert node.publisher.publish.call_count == 3
        assert termios.tcgetattr(slave) == original_settings
        assert signal.getsignal(signal.SIGTERM) == original_handler
        node.destroy_node.assert_called_once()
