#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import threading
import time
import unittest
from unittest import mock

from geometry_msgs.msg import Twist
from sensor_msgs.msg import LaserScan

path = Path(__file__).resolve().parents[1] / 'scripts' / 'scan_cmd_vel_guard.py'
spec = importlib.util.spec_from_file_location('scan_guard', path)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class Publisher:
    def __init__(self):
        self.messages = []

    def publish(self, msg):
        self.messages.append(msg)


class Recorder:
    def __init__(self):
        self.states = []

    def observe(self, *args):
        self.states.append(args)


class ScanGuardTest(unittest.TestCase):
    def setUp(self):
        self.node = object.__new__(guard.ScanCmdVelGuard)
        self.node.scan_timeout_s = 0.35
        self.node.last_scan_receive = 10.0
        self.node.last_scan_stamp_ns = 10_000_000_000
        self.node.last_valid_scan_stamp_ns = 10_000_000_000
        self.node.scan_reason = 'fresh'
        self.now_ns = 10_000_000_000
        self.node.get_clock = lambda: mock.Mock(now=lambda: mock.Mock(nanoseconds=self.now_ns))
        self.node.last_command_receive = 10.2
        self.node.last_command = Twist()
        self.node.last_command.linear.x = 0.1
        self.node.publisher = Publisher()
        self.node.recorder = Recorder()

    def tick(self, now):
        self.now_ns = int(now * 1e9)
        with mock.patch.object(guard.time, 'monotonic', return_value=now):
            self.node.publish_command()

    def scan(self, stamp_ns, ranges=None, frame='laser'):
        msg = LaserScan()
        msg.header.frame_id = frame
        msg.header.stamp.sec = stamp_ns // 1_000_000_000
        msg.header.stamp.nanosec = stamp_ns % 1_000_000_000
        msg.range_min, msg.range_max = 0.1, 12.0
        msg.ranges = [1.0] if ranges is None else ranges
        with mock.patch.object(guard.time, 'monotonic', return_value=self.now_ns / 1e9):
            self.node.scan_callback(msg)

    def test_stale_scan_publishes_zero_and_recovery_forwards_fresh_input(self):
        self.tick(10.3)
        self.tick(10.36)
        self.assertAlmostEqual(self.node.publisher.messages[0].linear.x, 0.1)
        self.assertEqual(self.node.publisher.messages[1].linear.x, 0.0)
        self.assertEqual(self.node.recorder.states[1][:2], (False, True))
        self.node.last_scan_receive = 10.37
        self.node.last_scan_stamp_ns = 10_370_000_000
        self.tick(10.38)
        self.assertAlmostEqual(self.node.publisher.messages[2].linear.x, 0.1)
        self.assertEqual(self.node.recorder.states[2][:2], (True, True))

    def test_stale_command_remains_zero_even_when_scan_fresh(self):
        self.node.last_scan_receive = 10.4
        self.node.last_scan_stamp_ns = 10_400_000_000
        self.tick(10.5)
        self.assertEqual(self.node.publisher.messages[-1].linear.x, 0.0)
        self.assertEqual(self.node.recorder.states[-1][:2], (True, False))

    def test_diagnostic_failure_cannot_break_velocity_callback(self):
        self.node.recorder.observe = mock.Mock(side_effect=RuntimeError('broken logger'))
        self.tick(10.36)
        self.assertEqual(self.node.publisher.messages[-1].linear.x, 0.0)
        self.tick(10.37)
        self.assertEqual(len(self.node.publisher.messages), 2)

    def test_blocked_logger_drops_events_without_waiting(self):
        entered, release = threading.Event(), threading.Event()

        class Logger:
            def info(self, _msg):
                entered.set()
                release.wait(2.0)

        recorder = guard.TransitionRecorder(Logger(), capacity=1)
        try:
            recorder.observe(False, False, None, None, 1.0, 'no_scan')
            self.assertTrue(entered.wait(1.0))
            recorder.observe(True, False, 0.01, None, 2.0, 'fresh')
            start = time.monotonic()
            recorder.observe(False, False, 0.4, None, 3.0, 'scan_expired')
            self.assertLess(time.monotonic() - start, 0.1)
            self.assertEqual(recorder.dropped, 1)
        finally:
            release.set()
            recorder.close()

    def test_replayed_and_old_source_stamps_fail_closed_until_new_scan(self):
        self.now_ns = 10_100_000_000
        self.scan(10_050_000_000)
        self.assertEqual(self.node.scan_reason, 'fresh')
        self.scan(10_050_000_000)
        self.assertEqual(self.node.scan_reason, 'stamp_not_increasing')
        self.tick(10.11)
        self.assertEqual(self.node.publisher.messages[-1].linear.x, 0.0)
        self.now_ns = 11_000_000_000
        self.scan(10_100_000_000)
        self.assertEqual(self.node.scan_reason, 'source_time_stale')
        self.scan(10_950_000_000)
        self.assertEqual(self.node.scan_reason, 'fresh')
        self.node.last_command_receive = 11.0
        self.tick(11.01)
        self.assertAlmostEqual(self.node.publisher.messages[-1].linear.x, 0.1)

    def test_empty_invalid_or_far_future_scan_revokes_prior_scan(self):
        self.now_ns = 10_100_000_000
        self.scan(10_050_000_000, ranges=[])
        self.assertEqual(self.node.scan_reason, 'invalid_scan')
        self.tick(10.11)
        self.assertEqual(self.node.publisher.messages[-1].linear.x, 0.0)
        self.now_ns = 10_200_000_000
        self.scan(11_000_000_000)
        self.assertEqual(self.node.scan_reason, 'source_time_stale')

    def test_source_time_expires_even_when_receive_time_is_recent(self):
        self.node.last_scan_receive = 10.4
        self.node.last_scan_stamp_ns = 10_000_000_000
        self.node.last_command_receive = 10.4
        self.tick(10.41)
        self.assertEqual(self.node.publisher.messages[-1].linear.x, 0.0)


if __name__ == '__main__':
    unittest.main()
