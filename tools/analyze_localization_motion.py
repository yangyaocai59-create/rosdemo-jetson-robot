#!/usr/bin/env python3
"""Summarize manual trials, STOP feedback, and same-stamp odometry/TF."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from localization_observer import series_summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Finished observer JSONL")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = defaultdict(list)
    for line in args.input.read_text().splitlines():
        record = json.loads(line)
        rows[record.pop("topic")].append(record)
    groups = []
    commands = rows["/cmd_vel"]
    for command in commands:
        direction = ("forward" if command["vx"] > 0 else
                     "reverse" if command["vx"] < 0 else
                     "ccw" if command["wz"] > 0 else
                     "cw" if command["wz"] < 0 else None)
        if direction:
            if (not groups or groups[-1]["direction"] != direction or
                    command["received"] - groups[-1]["end"] > 2):
                groups.append({"direction": direction, "start": command["received"],
                               "end": command["received"]})
            else:
                groups[-1]["end"] = command["received"]
    results = []
    for index, group in enumerate(groups):
        trial = {**group, "analysis_start": group["start"] - .25,
                 "analysis_end": group["end"] + .75, "topics": {}}
        for topic in ("/odom", "/wheel/odometry", "/imu/data_raw", "/tf:odom->base_footprint"):
            samples = [r for r in rows[topic] if
                       trial["analysis_start"] <= r["received"] <= trial["analysis_end"]]
            summary = series_summary(samples)
            if "position_delta_m" in summary:
                dx, dy, _ = summary["position_delta_m"]
                heading = samples[0]["yaw"]
                summary["forward_displacement_m"] = dx * math.cos(heading) + dy * math.sin(heading)
            trial["topics"][topic] = summary
        trial["wheel_filter_path_difference_mm"] = 1000 * (
            trial["topics"]["/odom"]["path_length_m"] -
            trial["topics"]["/wheel/odometry"]["path_length_m"])
        trial["gyro_filter_yaw_difference_deg"] = (
            trial["topics"]["/odom"]["yaw_delta_deg"] -
            trial["topics"]["/imu/data_raw"]["gyro_integral_deg"])
        zero = next((r for r in commands if r["received"] > group["end"] and
                     r["vx"] == 0 and r["wz"] == 0), None)
        stop_end = groups[index + 1]["start"] - .2 if index + 1 < len(groups) else float("inf")
        if zero:
            stopped = [r for r in rows["/joint_states"] if zero["received"] <= r["received"] < stop_end
                       and all(abs(v) <= 1e-6 for v in r["velocity"])]
            settled = [r for r in rows["/joint_states"] if zero["received"] + .5 <= r["received"] < stop_end]
            idle = [r for r in rows["/diagnostics"] if r["name"] == "rosdemo_base/chassis" and
                    zero["received"] <= r["received"] < stop_end and
                    r["values"].get("runtime_state") == "1" and
                    r["values"].get("requested_linear_x_mm_s") == "0" and
                    r["values"].get("requested_angular_z_mrad_s") == "0" and r["level"] == 0]
            trial["stop"] = {
                "first_zero_command_s": zero["received"],
                "first_zero_wheels_after_s": stopped[0]["received"] - zero["received"] if stopped else None,
                "idle_confirmed": bool(idle),
                "settled_feedback_all_zero": bool(settled) and all(
                    all(abs(v) <= 1e-6 for v in r["velocity"]) for r in settled),
            }
        results.append(trial)
    odom = {r["stamp"]: r for r in rows["/odom"]}
    pairs = [(odom[r["stamp"]], r) for r in rows["/tf:odom->base_footprint"] if r["stamp"] in odom]
    tf_match = {
        "same_stamp_matches": len(pairs),
        "tf_messages": len(rows["/tf:odom->base_footprint"]),
        "max_position_error_m": max((math.dist(a["position"], b["position"]) for a, b in pairs), default=None),
        "max_yaw_error_deg": max((abs(math.degrees(math.remainder(a["yaw"] - b["yaw"], 2 * math.pi)))
                                   for a, b in pairs), default=None),
    }
    levels = defaultdict(set)
    for record in rows["/diagnostics"]:
        levels[record["name"]].add(record["level"])
    report = {"input": str(args.input), "trials": results,
              "all_trials_stopped": bool(results) and all(
                  r.get("stop", {}).get("idle_confirmed") and
                  r.get("stop", {}).get("settled_feedback_all_zero") for r in results),
              "odom_tf_comparison": tf_match,
              "diagnostic_levels": {k: sorted(v) for k, v in levels.items()}}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"trial_directions": [r["direction"] for r in results],
                      "all_trials_stopped": report["all_trials_stopped"],
                      "odom_tf_comparison": tf_match}, indent=2))


if __name__ == "__main__":
    main()
