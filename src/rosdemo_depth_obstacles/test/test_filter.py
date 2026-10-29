"""One offline suite; no devices, motion topics or live TF publishers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np
from rclpy.time import Time
from rclpy.clock import ClockType
from sensor_msgs_py import point_cloud2
from std_msgs.msg import Header
from tf2_ros import LookupException

path = Path(__file__).resolve().parents[1] / 'scripts' / 'depth_obstacles.py'
spec = importlib.util.spec_from_file_location('depth_obstacles', path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Filtering(unittest.TestCase):
    def test_invalid_range_and_height(self):
        out, valid = m.filter_points(
            [[1, 0, .2], [float('nan'), 0, .2], [float('inf'), 0, .2],
             [0, 0, 0], [3, 0, .2], [1, 0, 0], [1, 0, .8]],
            np.eye(3), np.zeros(3), m.DEFAULTS)
        self.assertEqual(valid, 3)
        np.testing.assert_allclose(out, [[1, 0, .2]])

    def test_optical_to_body(self):
        # optical right/down/forward -> body -left/-up/front
        rotation = np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]])
        out, _ = m.filter_points([[0, 0, .8], [.2, 0, 1]], rotation,
                                np.array([.15, 0, .1175]), m.DEFAULTS)
        np.testing.assert_allclose(out, [[.95, 0, .1175], [1.15, -.2, .1175]], atol=1e-6)

    def test_self_mask_and_voxel(self):
        p = dict(m.DEFAULTS, min_range_m=.01)
        out, _ = m.filter_points([[.1, 0, .2], [1, 0, .2], [1.001, 0, .201]],
                                np.eye(3), np.zeros(3), p)
        self.assertEqual(len(out), 1)

    def test_all_invalid(self):
        out, valid = m.filter_points([[float('nan'), 0, 0]], np.eye(3), np.zeros(3), m.DEFAULTS)
        self.assertEqual(valid, 0)
        self.assertEqual(out.shape, (0, 3))

    def test_bad_quaternion(self):
        with self.assertRaises(ValueError):
            m.rotation_matrix(SimpleNamespace(x=0, y=0, z=0, w=0))

    def test_clearing_keeps_observed_floor_rejects_ghosts_and_missing(self):
        out = m.clearing_points([[1, 0, 0], [1, 0, -.1], [float('nan'), 0, .2],
                                 [0, 0, 0], [5, 0, .1], [1, 0, 2], [1, 0, .4]],
                                np.eye(3), np.zeros(3), m.DEFAULTS)
        np.testing.assert_allclose(out, [[1, 0, 0], [1, 0, .4]])

    def test_clearing_retains_farther_background_without_marking(self):
        points = [[3.0, 0, .2]]
        out = m.clearing_points(points, np.eye(3), np.zeros(3), m.DEFAULTS)
        np.testing.assert_allclose(out, points)
        marked, valid = m.filter_points(points, np.eye(3), np.zeros(3), m.DEFAULTS)
        self.assertEqual(len(marked), 0)
        self.assertEqual(valid, 0)

    def test_clearing_optical_frame_transform(self):
        rotation = np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]])
        out = m.clearing_points([[0, .1, 1], [0, .3, 1]], rotation,
                               np.array([.15, 0, .1375]), m.DEFAULTS)
        np.testing.assert_allclose(out, [[1.15, 0, .0375]], atol=1e-6)

    def test_clearing_preserves_distinct_rays_in_same_endpoint_voxel(self):
        points = [[1.001, .001, .201], [1.019, .019, .219]]
        out = m.clearing_points(points, np.eye(3), np.zeros(3), m.DEFAULTS)
        np.testing.assert_allclose(out, points)

    def test_far_background_frame_can_clear_without_near_marks(self):
        node = self.fake_node(points=[[3., 0., .2]])
        node.p['publish_clearing'] = True
        node.clear_pub = Mock()
        m.DepthObstacles.process(node)
        node.reject.assert_not_called()
        output = node.pub.publish.call_args.args[0]
        self.assertEqual(output.width, 0)
        self.assertEqual(node.clear_pub.publish.call_args.args[0].width, 1)

    def test_missing_depth_cannot_clear_even_when_clearing_enabled(self):
        node = self.fake_node(points=[[0., 0., 0.]])
        node.p['publish_clearing'] = True
        node.clear_pub = Mock()
        m.DepthObstacles.process(node)
        node.reject.assert_called_once_with('no_valid_depth')
        node.pub.publish.assert_not_called()
        node.clear_pub.publish.assert_not_called()

    def fake_node(self, stamp=10.0, frame='camera_depth_optical_frame', points=None):
        node = SimpleNamespace(p=m.DEFAULTS.copy(), last_stamp=None, dropped=0,
                               count=0, pub=Mock(), buffer=Mock(), reject=Mock())
        now = Time(seconds=10.1, clock_type=ClockType.ROS_TIME)
        node.get_clock = lambda: SimpleNamespace(now=lambda: now)
        header = Header(stamp=Time(seconds=stamp).to_msg(), frame_id=frame)
        node.latest = point_cloud2.create_cloud_xyz32(header, points or [[1, 0, .2]])
        node.buffer.lookup_transform.return_value = SimpleNamespace(transform=SimpleNamespace(
            translation=SimpleNamespace(x=0, y=0, z=0),
            rotation=SimpleNamespace(x=0, y=0, z=0, w=1)))
        return node

    def test_timestamp_frame_and_tf_rejection(self):
        for stamp, frame, reason in [
            (9., 'camera_depth_optical_frame', 'stale_or_invalid_timestamp'),
            (11., 'camera_depth_optical_frame', 'stale_or_invalid_timestamp'),
            (10., 'wrong_frame', 'unexpected_optical_frame')]:
            node = self.fake_node(stamp, frame)
            m.DepthObstacles.process(node)
            node.reject.assert_called_once_with(reason)
            node.pub.publish.assert_not_called()
        node = self.fake_node()
        node.buffer.lookup_transform.side_effect = LookupException('missing')
        m.DepthObstacles.process(node)
        node.reject.assert_called_once_with('missing_tf_at_cloud_timestamp')
        node.pub.publish.assert_not_called()

    def test_no_depth_does_not_publish_free_space(self):
        node = self.fake_node(points=[[0, 0, 0]])
        m.DepthObstacles.process(node)
        node.reject.assert_called_once_with('no_valid_depth')
        node.pub.publish.assert_not_called()

    def test_output_preserves_stamp_and_transforms_frame(self):
        node = self.fake_node()
        stamp = node.latest.header.stamp
        m.DepthObstacles.process(node)
        node.reject.assert_not_called()
        output = node.pub.publish.call_args.args[0]
        self.assertEqual(output.header.stamp, stamp)
        self.assertEqual(output.header.frame_id, 'base_footprint')
        self.assertEqual(node.count, 1)


if __name__ == '__main__':
    unittest.main()
