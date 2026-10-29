#!/usr/bin/env python3
"""Compute a short path only. Never sends NavigateToPose, FollowPath or velocity."""
import argparse
import json
import math
import time
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.action import ComputePathToPose
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from tf2_ros import Buffer, TransformListener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--distance', type=float, default=.4)
    args = parser.parse_args()
    if not math.isfinite(args.distance) or not .1 <= args.distance <= .5:
        parser.error('distance must be within 0.1..0.5 m for this preview')
    args.output.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node('compute_path_only_preview')
    buffer = Buffer()
    listener = TransformListener(buffer, node)
    maps, wheels, commands = [], [], []
    qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    subscriptions = [
        node.create_subscription(OccupancyGrid, '/global_costmap/costmap', maps.append, qos),
        node.create_subscription(JointState, '/joint_states',
                                 lambda m: wheels.append(list(m.velocity)), qos_profile_sensor_data),
        node.create_subscription(Twist, '/cmd_vel',
                                 lambda m: commands.append([m.linear.x, m.angular.z]), qos_profile_sensor_data),
    ]
    end = time.monotonic() + 18
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=.05)
        if maps and len(wheels) >= 20 and buffer.can_transform('map', 'base_footprint', rclpy.time.Time()):
            break
    assert maps and len(wheels) >= 20, 'Insufficient fresh costmap/wheel data'
    assert maps[-1].header.frame_id == 'map'
    assert not node.get_publishers_info_by_topic('/cmd_vel'), 'Real cmd_vel publisher exists'
    assert any(p.node_name == 'collision_monitor' for p in
               node.get_publishers_info_by_topic('/navigation/cmd_vel_preview')), 'Preview endpoint missing'
    assert all(abs(v) < 1e-9 for row in wheels[-20:] for v in row), 'Wheels moving'
    t = buffer.lookup_transform('map', 'base_footprint', rclpy.time.Time())
    q = t.transform.rotation
    yaw = math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))
    x, y = t.transform.translation.x, t.transform.translation.y
    gx, gy = x + args.distance*math.cos(yaw), y + args.distance*math.sin(yaw)
    grid = maps[-1]
    origin_q = grid.info.origin.orientation
    assert abs(origin_q.x) + abs(origin_q.y) + abs(origin_q.z) < 1e-8, 'Rotated grid requires explicit conversion'

    def cost(px, py):
        col = math.floor((px-grid.info.origin.position.x)/grid.info.resolution)
        row = math.floor((py-grid.info.origin.position.y)/grid.info.resolution)
        return int(grid.data[row*grid.info.width+col]) if 0 <= col < grid.info.width and 0 <= row < grid.info.height else -1

    corridor_costs = [cost(x+(gx-x)*i/40, y+(gy-y)*i/40) for i in range(41)]
    assert all(0 <= v < 99 for v in corridor_costs), 'Candidate center line is unknown or collision cost'
    goal = ComputePathToPose.Goal()
    goal.goal.header.frame_id = 'map'
    goal.goal.header.stamp = node.get_clock().now().to_msg()
    goal.goal.pose.position.x, goal.goal.pose.position.y = gx, gy
    goal.goal.pose.orientation.z, goal.goal.pose.orientation.w = math.sin(yaw/2), math.cos(yaw/2)
    goal.planner_id, goal.use_start = 'GridBased', False
    request = dict(action='/compute_path_to_pose', forward_distance_m=args.distance,
                   observed_start={'x': x, 'y': y, 'yaw': yaw},
                   goal={'x': gx, 'y': gy, 'yaw': yaw, 'frame': 'map'},
                   planner_id=goal.planner_id, use_start=False, candidate_line_costs=corridor_costs)
    (args.output/'request.json').write_text(json.dumps(request, indent=2)+'\n')
    client = ActionClient(node, ComputePathToPose, '/compute_path_to_pose')
    assert client.wait_for_server(timeout_sec=12), 'Planner action unavailable'
    future = client.send_goal_async(goal)
    rclpy.spin_until_future_complete(node, future, timeout_sec=8)
    assert future.done() and future.result() and future.result().accepted, 'Planner rejected request'
    handle = future.result()
    future = handle.get_result_async()
    rclpy.spin_until_future_complete(node, future, timeout_sec=15)
    if not future.done():
        cancel = handle.cancel_goal_async()
        rclpy.spin_until_future_complete(node, cancel, timeout_sec=3)
        raise RuntimeError('Planner timed out; cancellation requested')
    response = future.result()
    path = response.result.path
    points = [[v.pose.position.x, v.pose.position.y] for v in path.poses]
    assert response.status == 4 and len(points) >= 2, 'No successful path returned'
    end = time.monotonic()+3
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=.05)
    result = dict(action_status=response.status, path_frame=path.header.frame_id,
                  points=points, path_length_m=sum(math.dist(a,b) for a,b in zip(points,points[1:])),
                  goal_endpoint_difference_m=math.dist(points[-1], [gx,gy]),
                  planning_time_s=response.result.planning_time.sec+response.result.planning_time.nanosec*1e-9,
                  path_center_costs=[cost(*point) for point in points],
                  actual_cmd_vel_publishers=[p.node_name for p in node.get_publishers_info_by_topic('/cmd_vel')],
                  actual_command_messages=commands,
                  max_abs_wheel_speed=max(abs(v) for row in wheels for v in row),
                  navigate_to_pose_or_follow_path_sent=False, velocity_publisher_created=False)
    (args.output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='points'}, indent=2))
    assert not result['actual_cmd_vel_publishers'] and not commands and result['max_abs_wheel_speed']==0
    client.destroy()
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
