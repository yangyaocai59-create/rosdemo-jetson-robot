#!/usr/bin/env python3
"""Read-only ROS 2 sampling for the staged Jetson localization migration."""

import argparse
import json
import math
from pathlib import Path
import statistics
import time

from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import Imu, JointState
from tf2_msgs.msg import TFMessage


def stamp_seconds(stamp):
    return stamp.sec + stamp.nanosec * 1e-9


def yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y),
                      1 - 2 * (q.y * q.y + q.z * q.z))


def series_summary(rows):
    if not rows:
        return {"count": 0}
    result = {"count": len(rows), "frames": sorted({r["frame"] for r in rows})}
    if len(rows) > 1:
        for key in ("received", "stamp"):
            gaps = [b[key] - a[key] for a, b in zip(rows, rows[1:])]
            span = rows[-1][key] - rows[0][key]
            result[key + "_hz"] = (len(rows) - 1) / span if span > 0 else None
            result[key + "_max_gap_s"] = max(gaps)
            result[key + "_nonincreasing"] = sum(g <= 0 for g in gaps)
    if "position" in rows[0]:
        first = rows[0]["position"]
        result["child_frames"] = sorted({r["child"] for r in rows})
        result["position_delta_m"] = [b - a for a, b in
                                        zip(first, rows[-1]["position"])]
        result["max_position_offset_m"] = max(
            math.dist(first, r["position"]) for r in rows)
        result["path_length_m"] = sum(math.dist(a["position"], b["position"])
                                      for a, b in zip(rows, rows[1:]))
        result["yaw_delta_deg"] = math.degrees(sum(
            math.remainder(b["yaw"] - a["yaw"], 2 * math.pi)
            for a, b in zip(rows, rows[1:])))
        if "vx" in rows[0]:
            result["max_abs_vx_m_s"] = max(abs(r["vx"]) for r in rows)
            result["max_abs_vy_m_s"] = max(abs(r["vy"]) for r in rows)
        result["all_finite"] = all(r["finite"] for r in rows)
        if "pose_variance" in rows[0]:
            result["first_pose_variance_x_y_yaw"] = rows[0]["pose_variance"]
            result["last_pose_variance_x_y_yaw"] = rows[-1]["pose_variance"]
            result["first_twist_variance_vx_vy_wz"] = rows[0]["twist_variance"]
            result["last_twist_variance_vx_vy_wz"] = rows[-1]["twist_variance"]
            result["max_twist_variance_vx_vy_wz"] = [max(r["twist_variance"][i] for r in rows) for i in range(3)]
    elif "gyro_z" in rows[0]:
        values = [r["gyro_z"] for r in rows]
        result["gyro_z_mean_rad_s"] = statistics.mean(values)
        result["gyro_z_std_rad_s"] = statistics.pstdev(values)
        result["gyro_integral_deg"] = math.degrees(sum(
            (a["gyro_z"] + b["gyro_z"]) / 2 * (b["stamp"] - a["stamp"])
            for a, b in zip(rows, rows[1:]) if b["stamp"] > a["stamp"]))
        result["first_covariances"] = rows[0]["covariances"]
        result["all_finite"] = all(r["finite"] for r in rows)
    elif "velocity" in rows[0]:
        result["max_abs_wheel_rad_s"] = max(
            (abs(v) for r in rows for v in r["velocity"]), default=0)
        if "joint_position" in rows[0]:
            first = rows[0]["joint_position"]
            result["joint_names"] = rows[0]["joint_names"]
            result["joint_position_delta_rad"] = [
                b - a for a, b in zip(first, rows[-1]["joint_position"])]
            result["max_abs_joint_position_offset_rad"] = [
                max(abs(r["joint_position"][i] - value) for r in rows)
                for i, value in enumerate(first)]
    else:
        result["max_abs_vx_m_s"] = max(abs(r["vx"]) for r in rows)
        result["max_abs_wz_rad_s"] = max(abs(r["wz"]) for r in rows)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--output", type=Path, required=True,
                        help="JSON summary; matching .jsonl contains samples")
    parser.add_argument("--stop-file", type=Path,
                        help="Finish cleanly when this file appears")
    parser.add_argument("--sensor-depth", type=int, default=5,
                        help="Best-effort receive queue depth; use 200 for timing checks")
    parser.add_argument("--checkpoint-seconds", type=float, default=0,
                        help="Write a small progress JSON periodically")
    parser.add_argument("--checkpoint-tail", type=int, default=0,
                        help="Limit progress statistics to the latest N samples; final summary stays complete")
    args = parser.parse_args()
    if args.duration <= 0:
        parser.error("duration must be positive")
    if args.sensor_depth < 1 or args.checkpoint_seconds < 0 or args.checkpoint_tail < 0:
        parser.error("sensor depth must be positive and checkpoint interval nonnegative")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node("localization_observer")
    rows = {t: [] for t in ("/odom", "/wheel/odometry", "/imu/data_raw",
                            "/odometry/filtered_shadow", "/joint_states", "/cmd_vel",
                            "/tf:odom->base_footprint")}
    diagnostics = {}
    levels = {}
    tf_edges = {}
    subscriptions = []
    start = time.monotonic() + 3  # Allow DDS discovery before measurement.
    next_checkpoint = start + args.checkpoint_seconds
    sensor_qos = QoSProfile(depth=args.sensor_depth,
                            reliability=qos_profile_sensor_data.reliability)

    with args.output.with_suffix(".jsonl").open("w") as stream:
        def record(topic, msg):
            now = time.monotonic()
            if now < start:
                return
            if isinstance(msg, Twist):
                row = {"received": now - start, "stamp": node.get_clock().now().nanoseconds * 1e-9,
                       "frame": "", "vx": msg.linear.x, "wz": msg.angular.z}
            else:
                row = {"received": now - start, "stamp": stamp_seconds(msg.header.stamp),
                       "frame": msg.header.frame_id}
            if isinstance(msg, Twist):
                pass
            elif isinstance(msg, Odometry):
                p, q, v = msg.pose.pose.position, msg.pose.pose.orientation, msg.twist.twist
                row.update(position=[p.x, p.y, p.z], yaw=yaw(q),
                           child=msg.child_frame_id, vx=v.linear.x, vy=v.linear.y,
                           wz=v.angular.z,
                           pose_variance=[msg.pose.covariance[i] for i in (0, 7, 35)],
                           twist_variance=[msg.twist.covariance[i] for i in (0, 7, 35)])
                values = list(msg.pose.covariance) + list(msg.twist.covariance)
                values += [p.x, p.y, p.z, q.x, q.y, q.z, q.w,
                           v.linear.x, v.linear.y, v.linear.z,
                           v.angular.x, v.angular.y, v.angular.z]
                row["finite"] = all(math.isfinite(x) for x in values)
            elif isinstance(msg, Imu):
                row["gyro_z"] = msg.angular_velocity.z
                row["covariances"] = {
                    "orientation": list(msg.orientation_covariance),
                    "angular_velocity": list(msg.angular_velocity_covariance),
                    "linear_acceleration": list(msg.linear_acceleration_covariance)}
                row["finite"] = all(math.isfinite(x) for x in (
                    msg.angular_velocity.x, msg.angular_velocity.y, msg.angular_velocity.z,
                    msg.linear_acceleration.x, msg.linear_acceleration.y,
                    msg.linear_acceleration.z))
            else:
                row["velocity"] = list(msg.velocity)
                row["joint_position"] = list(msg.position)
                row["joint_names"] = list(msg.name)
            rows[topic].append(row)
            stream.write(json.dumps({"topic": topic, **row}) + "\n")

        def diagnostic(msg):
            for status in msg.status:
                level = status.level[0] if isinstance(status.level, bytes) else status.level
                diagnostics[status.name] = {"level": level, "message": status.message,
                                             "values": {v.key: v.value for v in status.values}}
                if time.monotonic() >= start:
                    levels.setdefault(status.name, set()).add(level)
                    stream.write(json.dumps({"topic": "/diagnostics", "received": time.monotonic() - start,
                                             "name": status.name, **diagnostics[status.name]}) + "\n")

        def tf(msg):
            for transform in msg.transforms:
                edge = transform.header.frame_id + " -> " + transform.child_frame_id
                tf_edges[edge] = tf_edges.get(edge, 0) + 1
                if edge == "odom -> base_footprint" and time.monotonic() >= start:
                    p, q = transform.transform.translation, transform.transform.rotation
                    row = {"received": time.monotonic() - start,
                           "stamp": stamp_seconds(transform.header.stamp),
                           "frame": transform.header.frame_id, "child": transform.child_frame_id,
                           "position": [p.x, p.y, p.z], "yaw": yaw(q),
                           "finite": all(math.isfinite(v) for v in (p.x, p.y, p.z, q.x, q.y, q.z, q.w))}
                    rows["/tf:odom->base_footprint"].append(row)
                    stream.write(json.dumps({"topic": "/tf:odom->base_footprint", **row}) + "\n")

        for topic, msg_type in (("/odom", Odometry), ("/wheel/odometry", Odometry), ("/imu/data_raw", Imu),
                                ("/odometry/filtered_shadow", Odometry),
                                ("/joint_states", JointState), ("/cmd_vel", Twist)):
            subscriptions.append(node.create_subscription(
                msg_type, topic, lambda msg, t=topic: record(t, msg), sensor_qos))
        subscriptions.append(node.create_subscription(DiagnosticArray, "/diagnostics",
                                                       diagnostic, 10))
        subscriptions.append(node.create_subscription(TFMessage, "/tf", tf, 100))
        subscriptions.append(node.create_subscription(
            TFMessage, "/tf_static", tf,
            QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)))
        try:
            while rclpy.ok() and time.monotonic() < start + args.duration:
                if args.stop_file and args.stop_file.exists():
                    break
                rclpy.spin_once(node, timeout_sec=0.05)
                if args.checkpoint_seconds and time.monotonic() >= next_checkpoint:
                    progress = {"elapsed_s": time.monotonic() - start,
                                "checkpoint_tail": args.checkpoint_tail,
                                "total_counts": {t: len(r) for t, r in rows.items()},
                                "topics": {t: series_summary(r[-args.checkpoint_tail:] if args.checkpoint_tail else r) for t, r in rows.items()},
                                "diagnostics_latest": diagnostics,
                                "diagnostic_levels_observed": {k: sorted(v) for k, v in levels.items()}}
                    args.output.with_suffix(".progress.json").write_text(json.dumps(progress, indent=2) + "\n")
                    stream.flush()
                    next_checkpoint = time.monotonic() + args.checkpoint_seconds
        except KeyboardInterrupt:
            pass
        publishers = {}
        for topic in list(rows) + ["/tf", "/tf_static"]:
            if topic.startswith("/tf:"):
                continue
            infos = node.get_publishers_info_by_topic(topic)
            publishers[topic] = [p.node_namespace.rstrip("/") + "/" + p.node_name
                                  for p in infos]
        summary = {
            "duration_requested_s": args.duration,
            "duration_observed_s": max(0, time.monotonic() - start),
            "sensor_depth": args.sensor_depth,
            "topics": {t: series_summary(r) for t, r in rows.items()},
            "publishers": publishers,
            "tf_edges_observed": tf_edges,
            "diagnostics_latest": diagnostics,
            "diagnostic_levels_observed": {k: sorted(v) for k, v in levels.items()},
        }
        args.output.write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary, indent=2))
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
