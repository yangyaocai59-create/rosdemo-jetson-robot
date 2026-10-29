#!/usr/bin/env python3
"""Small visualization-only cloud; no obstacle or motion interfaces."""
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2


class Preview(Node):
    def __init__(self):
        super().__init__('d455_cloud_preview')
        self.latest = None
        self.create_subscription(PointCloud2, '/camera/depth/color/points',
                                 self.receive, qos_profile_sensor_data)
        self.pub = self.create_publisher(PointCloud2, '/perception/depth/preview_points',
                                         qos_profile_sensor_data)
        self.create_timer(.5, self.update)

    def receive(self, msg):
        self.latest = msg

    def update(self):
        msg, self.latest = self.latest, None
        if msg is None:
            return
        age = (self.get_clock().now()-Time.from_msg(msg.header.stamp)).nanoseconds/1e9
        if not 0 <= age <= .5:
            return
        xyz = point_cloud2.read_points_numpy(msg, field_names=('x', 'y', 'z')).reshape(-1, 3)
        xyz = xyz[np.isfinite(xyz).all(axis=1)]
        xyz = xyz[(xyz[:, 2] >= .3) & (xyz[:, 2] <= 3.)]
        if len(xyz):
            _, keep = np.unique(np.floor(xyz/.04).astype(np.int32), axis=0, return_index=True)
            xyz = xyz[np.sort(keep)]
        self.pub.publish(point_cloud2.create_cloud_xyz32(msg.header, xyz))


if __name__ == '__main__':
    rclpy.init()
    node = Preview()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
