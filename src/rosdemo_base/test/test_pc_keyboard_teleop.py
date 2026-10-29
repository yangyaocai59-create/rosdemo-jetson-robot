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
"""Offline held-key tests: no desktop, ROS graph or hardware commands."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


PATH = Path(__file__).parents[1] / 'scripts' / 'pc_keyboard_teleop.py'
SPEC = importlib.util.spec_from_file_location('pc_keyboard_teleop', PATH)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def ready():
    control = module.HoldController()
    assert control.sample(set(), True, True, 0.0) == module.ZERO
    return control


def test_hold_without_repeat_keeps_constant_velocity():
    control = ready()
    for tick in range(1, 251):
        assert control.sample({'i'}, True, True, tick * 0.02) == (0.06, 0.0)


def test_key_release_stops_in_next_sample():
    control = ready()
    assert control.sample({'i'}, True, True, 0.02) == (0.06, 0.0)
    assert control.sample(set(), True, True, 0.04) == module.ZERO


@pytest.mark.parametrize('inhibit', ['focus', 'health', 'delay', 'event'])
def test_inhibits_cannot_resume_with_key_still_held(inhibit):
    control = ready()
    assert control.sample({'i'}, True, True, 0.02) == (0.06, 0.0)
    when = 0.04
    if inhibit == 'event':
        control.inhibit('Window focus changed')
    if inhibit == 'delay':
        when = 0.50
    assert control.sample({'i'}, inhibit != 'focus', inhibit != 'health', when) == module.ZERO
    assert control.sample({'i'}, True, True, when + 0.02) == module.ZERO
    assert control.sample(set(), True, True, when + 0.04) == module.ZERO
    assert control.sample({'i'}, True, True, when + 0.06) == (0.06, 0.0)


def test_stop_key_requires_release_instead_of_resuming_previous_direction():
    control = ready()
    control.sample({'i'}, True, True, 0.02)
    assert control.sample({'i', 'k'}, True, True, 0.04) == module.ZERO
    assert control.sample({'i'}, True, True, 0.06) == module.ZERO
    assert control.sample(set(), True, True, 0.08) == module.ZERO
    assert control.sample({'i'}, True, True, 0.10) == (0.06, 0.0)


def test_conflicting_directions_stop_but_identical_aliases_do_not():
    control = ready()
    assert control.sample({'i', 'up'}, True, True, 0.02) == (0.06, 0.0)
    assert control.sample({'i', ','}, True, True, 0.04) == module.ZERO
    assert control.sample({'i'}, True, True, 0.06) == module.ZERO


def test_publish_heartbeat_is_20hz_without_key_repeat_events():
    clock = module.PublishClock()
    sent = [tick * 0.02 for tick in range(250)
            if clock.due(tick * 0.02, (0.06, 0.0))]
    assert len(sent) == 100
    assert max(b - a for a, b in zip(sent, sent[1:])) < 0.061


def test_publish_stops_immediately_and_skips_missed_heartbeat_backlog():
    clock = module.PublishClock()
    assert clock.due(0.0, (0.06, 0.0))
    assert clock.due(0.01, module.ZERO)
    assert clock.due(1.0, module.ZERO)
    assert not clock.due(1.0, module.ZERO)


@pytest.mark.parametrize('linear,angular', [
    (0, .2), (.21, .2), (.06, 1.6), (float('nan'), .2), (.06, float('inf'))])
def test_invalid_speeds_are_rejected(linear, angular):
    with pytest.raises(ValueError):
        module.HoldController(linear, angular)


def test_no_desktop_exits_before_creating_a_ros_publisher(monkeypatch):
    monkeypatch.delenv('DISPLAY', raising=False)
    monkeypatch.delenv('WAYLAND_DISPLAY', raising=False)
    assert module.main() == 1


@pytest.mark.parametrize('duplicate', [False, True])
def test_desktop_loop_publishes_hold_release_focus_and_final_stop(monkeypatch, duplicate):
    """Exercise the real main loop with synthetic SDL/ROS interfaces, not a display."""
    now = [0.0]
    active = [False]
    sent = []
    callback = []
    monkeypatch.setenv('DISPLAY', ':test-with-fake-sdl-only')
    monkeypatch.setattr(module.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(module.time, 'sleep', lambda seconds: now.__setitem__(0, now[0] + seconds))

    def install(name, **attributes):
        stub = ModuleType(name)
        stub.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, stub)
        return stub

    def frame():
        return round(now[0] * 50)

    def held():
        moving = 110 <= frame() < 260 or 270 <= frame() < 290 or 300 <= frame() < 330
        return {key: moving and key == 'i' for key in set(module.BINDINGS) | module.STOP_KEYS}

    def events():
        return [SimpleNamespace(type=2)] if frame() == 275 else (
            [SimpleNamespace(type=3)] if frame() == 330 else [])

    install('pygame',
            display=SimpleNamespace(init=Mock(), set_mode=lambda size: Mock(),
                                    set_caption=Mock(), flip=Mock()),
            font=SimpleNamespace(init=Mock(), Font=lambda *args: Mock()),
            key=SimpleNamespace(set_repeat=Mock(), key_code=lambda name: name,
                                get_pressed=held, get_focused=lambda: not 275 <= frame() < 280),
            event=SimpleNamespace(get=events),
            time=SimpleNamespace(Clock=lambda: SimpleNamespace(
                tick=lambda rate: now.__setitem__(0, now[0] + 1 / rate))),
            draw=SimpleNamespace(rect=Mock()),
            Rect=lambda *args: SimpleNamespace(x=args[0], y=args[1]),
            QUIT=3, WINDOWFOCUSLOST=2, KEYDOWN=1,
            K_k='k', K_SPACE='space', K_ESCAPE='escape', quit=Mock())

    class Twist:
        def __init__(self):
            self.linear = SimpleNamespace(x=0.0)
            self.angular = SimpleNamespace(z=0.0)

    class Node:
        def __init__(self, name):
            self.name = name

        def declare_parameter(self, name, value):
            return SimpleNamespace(value=value)

        def create_publisher(self, *args):
            return SimpleNamespace(publish=lambda msg: sent.append(
                (now[0], msg.linear.x, msg.angular.z)))

        def create_subscription(self, kind, topic, receive, qos):
            callback.append(receive)
            return object()

        def get_publishers_info_by_topic(self, topic):
            names = [self.name, 'old_keyboard'] if duplicate else [self.name]
            return [SimpleNamespace(node_name=name) for name in names]

        def get_subscriptions_info_by_topic(self, topic):
            return [SimpleNamespace(node_name='rosdemo_base_driver')]

        def get_name(self):
            return self.name

        def get_logger(self):
            return Mock()

        def destroy_node(self):
            pass

    values = [SimpleNamespace(key=key, value=value) for key, value in
              [('runtime_state', '1'), ('runtime_fault', '0'), ('controller_fault', '0')]]
    diag = SimpleNamespace(status=[SimpleNamespace(name='rosdemo_base/chassis', values=values)])
    install('rclpy', init=lambda **args: active.__setitem__(0, True), ok=lambda: active[0],
            spin_once=lambda *args, **kwargs: [receive(diag) for receive in callback],
            shutdown=lambda: active.__setitem__(0, False))
    install('rclpy.node', Node=Node)
    install('rclpy.qos', QoSProfile=lambda **args: object(), qos_profile_sensor_data=object())
    install('rclpy.signals', SignalHandlerOptions=SimpleNamespace(NO=0))
    install('diagnostic_msgs.msg', DiagnosticArray=object)
    install('geometry_msgs.msg', Twist=Twist)
    result = module.main()
    assert result == (1 if duplicate else 0)
    assert all(vx == wz == 0.0 for _, vx, wz in sent[-3:])
    if duplicate:
        assert all(vx == wz == 0.0 for _, vx, wz in sent)
    else:
        cruise = [(vx, wz) for stamp, vx, wz in sent if 2.22 <= stamp < 5.19]
        assert len(cruise) >= 58 and all(command == (0.06, 0.0) for command in cruise)
        assert any(5.19 <= stamp < 5.23 and vx == wz == 0.0 for stamp, vx, wz in sent)
        assert all(vx == wz == 0.0 for stamp, vx, wz in sent if 275 <= round(stamp * 50) < 300)
        assert any(stamp >= 6.0 and vx == 0.06 for stamp, vx, _ in sent)
