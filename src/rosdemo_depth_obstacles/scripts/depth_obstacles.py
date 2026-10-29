#!/usr/bin/env python3
"""Staged geometric filtering only. Never publishes velocity or modifies TF."""
import math
import time

import numpy as np
import rclpy
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
from rclpy.time import Time
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2
from std_msgs.msg import Header
from tf2_ros import Buffer, TransformListener, TransformException


def rotation_matrix(q):
    a = np.array([q.x, q.y, q.z, q.w], dtype=float)
    norm = np.linalg.norm(a)
    if not np.isfinite(norm) or norm < 1e-8:
        raise ValueError('invalid TF quaternion')
    x, y, z, w = a / norm
    return np.array([
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def filter_points(points, rotation, translation, p):
    """Ranges at sensor origin; heights/self-mask at ground-aligned body origin.

    Select a real sample per voxel (never invent an averaged free-space ray).
    No-return points are discarded, not replaced by max-range endpoints.
    """
    points = np.asarray(points, dtype=np.float32).reshape(-1, 3)
    points = points[np.isfinite(points).all(axis=1)]
    ranges = np.linalg.norm(points, axis=1)
    points = points[(ranges >= p['min_range_m']) & (ranges <= p['max_range_m'])]
    valid_count = len(points)
    body = points @ rotation.T + translation
    body = body[(body[:, 2] >= p['min_height_m']) &
                (body[:, 2] <= p['max_height_m'])]
    pad = p['self_padding_m']
    inside = ((body[:, 0] >= -p['self_rear_m']-pad) &
              (body[:, 0] <= p['self_front_m']+pad) &
              (np.abs(body[:, 1]) <= p['self_half_width_m']+pad))
    body = body[~inside]
    if len(body):
        _, keep = np.unique(np.floor(body / p['voxel_size_m']).astype(np.int64),
                            axis=0, return_index=True)
        body = body[np.sort(keep)]
    return body.astype(np.float32), valid_count


def clearing_points(points, rotation, translation, p):
    """Measured endpoints only, including observed floor; no filled missing rays."""
    points = np.asarray(points, dtype=np.float32).reshape(-1, 3)
    points = points[np.isfinite(points).all(axis=1)]
    ranges = np.linalg.norm(points, axis=1)
    points = points[(ranges >= p['min_range_m']) & (ranges <= p['clearing_max_range_m'])]
    body = points @ rotation.T + translation
    # Exclude below-ground ghosts on glossy floor. Keep actual near-floor returns.
    body = body[(body[:, 2] >= 0.) & (body[:, 2] <= 1.5)]
    # Endpoints in one voxel can traverse different foreground voxels. Unlike
    # marking, clearing must retain these distinct measured lines of sight.
    return body.astype(np.float32)


DEFAULTS = dict(
    enabled=False, mounting_confirmed=False,
    input_topic='/camera/depth/color/points', input_frame='camera_depth_optical_frame',
    target_frame='base_footprint', output_topic='/perception/depth/obstacles',
    publish_clearing=False, clearing_topic='/perception/depth/clearing',
    clearing_max_range_m=4.0,
    max_age_s=0.5, max_rate_hz=5.0, min_range_m=0.30, max_range_m=2.5,
    min_height_m=0.06, max_height_m=0.50, voxel_size_m=0.04,
    self_front_m=0.16, self_rear_m=0.165, self_half_width_m=0.13, self_padding_m=0.02)


class DepthObstacles(Node):
    def __init__(self):
        super().__init__('depth_obstacles')
        self.p = {k: self.declare_parameter(k, v).value for k, v in DEFAULTS.items()}
        p = self.p
        for k, v in DEFAULTS.items():
            if isinstance(v, float) and (not math.isfinite(p[k]) or p[k] < 0):
                raise ValueError(f'invalid {k}')
        if (p['max_rate_hz'] <= 0 or p['max_age_s'] <= 0 or p['voxel_size_m'] <= 0
                or p['min_range_m'] >= p['max_range_m']
                or p['clearing_max_range_m'] < p['max_range_m']
                or p['min_height_m'] >= p['max_height_m']
                or p['target_frame'] != 'base_footprint'):
            raise ValueError('invalid limits or non-ground target frame')
        self.active = p['enabled'] and p['mounting_confirmed']
        self.latest = None
        self.last_stamp = None
        self.last_success = None
        self.reason = 'disabled' if not p['enabled'] else 'mounting_unconfirmed'
        self.count = self.dropped = self.valid = self.output_count = 0
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT,
                         durability=DurabilityPolicy.VOLATILE)
        self.diag = self.create_publisher(DiagnosticArray, '/perception/depth/diagnostics', 5)
        if self.active:
            self.reason = 'waiting_for_cloud'
            self.buffer = Buffer()
            self.listener = TransformListener(self.buffer, self)
            self.pub = self.create_publisher(PointCloud2, p['output_topic'], qos)
            if p['publish_clearing']:
                self.clear_pub = self.create_publisher(PointCloud2, p['clearing_topic'], qos)
            self.sub = self.create_subscription(PointCloud2, p['input_topic'], self.receive, qos)
            self.create_timer(1.0 / p['max_rate_hz'], self.process)
        self.create_timer(0.5, self.report)
        self.get_logger().info(f'active={self.active}; no motion interfaces; parameters require restart')

    def receive(self, msg):
        self.latest = msg  # bounded latest-frame queue

    def reject(self, reason):
        self.reason = reason
        self.dropped += 1

    def process(self):
        msg, self.latest = self.latest, None
        if msg is None:
            return
        stamp = Time.from_msg(msg.header.stamp)
        age = (self.get_clock().now() - stamp).nanoseconds / 1e9
        if stamp.nanoseconds <= 0 or age < -0.05 or age > self.p['max_age_s']:
            self.reject('stale_or_invalid_timestamp')
            return
        if self.last_stamp is not None and stamp.nanoseconds <= self.last_stamp:
            self.reject('duplicate_or_out_of_order')
            return
        self.last_stamp = stamp.nanoseconds
        if msg.header.frame_id != self.p['input_frame']:
            self.reject('unexpected_optical_frame')
            return
        if msg.width * msg.height > 1000000:
            self.reject('oversized_cloud')
            return
        try:
            tf = self.buffer.lookup_transform(self.p['target_frame'],
                                              msg.header.frame_id, stamp)
            t = tf.transform.translation
            xyz = point_cloud2.read_points_numpy(msg, field_names=('x', 'y', 'z'),
                                                 skip_nans=False)
            rotation = rotation_matrix(tf.transform.rotation)
            translation = np.array([t.x, t.y, t.z])
            out, valid = filter_points(xyz, rotation, translation, self.p)
            clear = (clearing_points(xyz, rotation, translation, self.p)
                     if self.p['publish_clearing'] else None)
        except TransformException:
            self.reject('missing_tf_at_cloud_timestamp')
            return
        except (ValueError, AssertionError, KeyError, TypeError) as exc:
            self.reject('invalid_cloud_or_tf:' + type(exc).__name__)
            return
        self.valid, self.output_count = valid, len(out)
        if valid == 0 and (clear is None or len(clear) == 0):
            self.reject('no_valid_depth')
            return
        if (self.get_clock().now() - stamp).nanoseconds / 1e9 > self.p['max_age_s']:
            self.reject('processing_exceeded_age_limit')
            return
        header = Header(stamp=msg.header.stamp, frame_id=self.p['target_frame'])
        self.pub.publish(point_cloud2.create_cloud_xyz32(header, out))
        if clear is not None and len(clear):
            self.clear_pub.publish(point_cloud2.create_cloud_xyz32(header, clear))
        self.last_success = time.monotonic()
        self.count += 1
        self.reason = 'ok'

    def report(self):
        stale = self.last_success is None or time.monotonic()-self.last_success > self.p['max_age_s']
        reason = 'input_timeout' if self.reason == 'ok' and stale else self.reason
        status = DiagnosticStatus(
            level=DiagnosticStatus.OK if reason == 'ok' else DiagnosticStatus.WARN,
            name='depth_obstacles', hardware_id='D455', message=reason,
            values=[KeyValue(key=k, value=str(v)) for k, v in dict(
                active=self.active, mounting_confirmed=self.p['mounting_confirmed'],
                processed=self.count, dropped=self.dropped,
                valid_depth_points=self.valid, obstacle_points=self.output_count,
                motion_control=False).items()])
        self.diag.publish(DiagnosticArray(
            header=Header(stamp=self.get_clock().now().to_msg()), status=[status]))


def main():
    rclpy.init()
    node = DepthObstacles()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
