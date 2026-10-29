#!/usr/bin/env python3
"""Read authoritative localization ownership, parameters, and lifecycle state."""

import argparse
from collections import Counter
import json
from pathlib import Path
import time

from lifecycle_msgs.srv import GetState
import rclpy
from rcl_interfaces.srv import GetParameters


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rclpy.init()
    node = rclpy.create_node("localization_runtime_check")
    end = time.monotonic() + 3
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
    report = {"nodes": node.get_node_names_and_namespaces(), "publishers": {},
              "subscribers": {}, "parameters": {}}
    for topic in ("/odom", "/wheel/odometry", "/imu/data_raw",
                  "/odometry/filtered_shadow", "/cmd_vel", "/tf", "/tf_static"):
        report["publishers"][topic] = [p.node_namespace.rstrip("/") + "/" + p.node_name
                                        for p in node.get_publishers_info_by_topic(topic)]
        report["subscribers"][topic] = [p.node_namespace.rstrip("/") + "/" + p.node_name
                                         for p in node.get_subscriptions_info_by_topic(topic)]
    for target, names in (
        ("rosdemo_base_driver", ["publish_tf", "command.require_calibrated_imu", "use_sim_time", "transport.device"]),
        ("rosdemo_ekf", ["publish_tf", "frequency", "two_d_mode", "use_sim_time", "odom0", "imu0",
                         "odom0_config", "imu0_config"])):
        client = node.create_client(GetParameters, "/" + target + "/get_parameters")
        if not client.wait_for_service(timeout_sec=3):
            report["parameters"][target] = {"error": "service unavailable"}
            continue
        future = client.call_async(GetParameters.Request(names=names))
        rclpy.spin_until_future_complete(node, future, timeout_sec=5)
        if not future.done():
            report["parameters"][target] = {"error": "service timed out"}
            continue
        values = {}
        for name, value in zip(names, future.result().values):
            values[name] = {1: value.bool_value, 2: value.integer_value, 3: value.double_value,
                            4: value.string_value, 6: list(value.bool_array_value)}.get(value.type)
        report["parameters"][target] = values
    client = node.create_client(GetState, "/rosdemo_base_driver/get_state")
    if client.wait_for_service(timeout_sec=2):
        future = client.call_async(GetState.Request())
        rclpy.spin_until_future_complete(node, future, timeout_sec=3)
        if future.done():
            report["driver_lifecycle"] = future.result().current_state.label
    counts = Counter(name for name, _ in report["nodes"])
    base = report["parameters"].get("rosdemo_base_driver", {})
    ekf = report["parameters"].get("rosdemo_ekf", {})
    report["ownership_ok"] = (
        report["publishers"]["/odom"] == ["/rosdemo_ekf"] and
        report["publishers"]["/wheel/odometry"] == ["/rosdemo_base_driver"] and
        "/rosdemo_ekf" in report["subscribers"]["/wheel/odometry"] and
        "/rosdemo_ekf" in report["subscribers"]["/imu/data_raw"] and
        not report["publishers"]["/odometry/filtered_shadow"] and
        counts["rosdemo_base_driver"] == 1 and counts["rosdemo_ekf"] == 1 and
        base.get("publish_tf") is False and base.get("command.require_calibrated_imu") is True and
        ekf.get("publish_tf") is True and ekf.get("odom0") == "/wheel/odometry" and
        report.get("driver_lifecycle") == "active")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    node.destroy_node()
    rclpy.shutdown()
    if not report["ownership_ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
