#!/usr/bin/env python3
"""Read-only comparison of one marked ground turn with recorded ROS data."""

import argparse
import bisect
import json
import math
from pathlib import Path
import re


def interpolate(rows, key, stamp):
    times = [row['stamp'] for row in rows]
    i = bisect.bisect_right(times, stamp)
    if i == 0 or i == len(rows):
        raise ValueError('Comparison boundary is outside recorded data')
    a, b = rows[i - 1], rows[i]
    return a[key] + (b[key] - a[key]) * (stamp - a['stamp']) / (b['stamp'] - a['stamp'])


def integrate(rows, key, lo, hi):
    points = [(lo, interpolate(rows, key, lo))]
    points.extend((row['stamp'], row[key]) for row in rows if lo < row['stamp'] < hi)
    points.append((hi, interpolate(rows, key, hi)))
    return sum((a[1] + b[1]) * 0.5 * (b[0] - a[0]) for a, b in zip(points, points[1:]))


def unwrapped(rows):
    result = []
    previous = None
    angle = 0.0
    for row in rows:
        if previous is None:
            angle = row['yaw']
        else:
            angle += math.remainder(row['yaw'] - previous, 2 * math.pi)
        result.append(dict(row, unwrapped_yaw=angle))
        previous = row['yaw']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    args = parser.parse_args()
    run = args.run
    plan = json.loads((run / 'test_plan.json').read_text())
    feedback = json.loads((run / 'operator_feedback.json').read_text())
    actual = feedback['settled_ground_angle_deg']
    if actual is None:
        raise ValueError('Independent final ground angle has not been supplied')
    rows = [json.loads(line) for line in (run / 'motion.jsonl').open()]
    raw = [json.loads(line) for line in (run / 'raw_v2_samples.jsonl').open()]
    topics = {topic: [row for row in rows if row['topic'] == topic] for topic in
              ('/cmd_vel', '/imu/data_raw', '/wheel/odometry', '/odom')}
    cmd = topics['/cmd_vel']
    nonzero = [row for row in cmd if row['vx'] != 0 or row['wz'] != 0]
    if not nonzero:
        raise ValueError('No movement command recorded')
    command_direction_valid = all(row['vx'] == 0 and row['wz'] * actual > 0
                                  for row in nonzero)
    final_zero = next(row for row in cmd if row['stamp'] > nonzero[-1]['stamp']
                      and row['vx'] == 0 and row['wz'] == 0)
    lo, hi = nonzero[0]['stamp'] - 0.25, final_zero['stamp'] + 1.0
    angles = {'imu_integral': math.degrees(integrate(topics['/imu/data_raw'], 'gyro_z', lo, hi)),
              'wheel_rate_integral': math.degrees(integrate(topics['/wheel/odometry'], 'wz', lo, hi))}
    for topic, key in (('/wheel/odometry', 'wheel_pose'), ('/odom', 'ekf_pose')):
        data = unwrapped(topics[topic])
        angles[key] = math.degrees(interpolate(data, 'unwrapped_yaw', hi)
                                   - interpolate(data, 'unwrapped_yaw', lo))
    states = []
    pattern = r'R4 STATUS t=(\d+) state=(\w+)\((\d+)\).*?requested=(-?\d+)mm/s,(-?\d+)mrad/s'
    for match in re.finditer(pattern, (run / 'driver.log').read_text()):
        states.append({'time_ms': int(match[1]), 'state': match[2],
                       'vx': int(match[4]), 'wz': int(match[5])})
    active_groups = []
    for state in states:
        if state['state'] == 'ACTIVE':
            if not active_groups or active_groups[-1].get('closed'):
                active_groups.append({'rows': []})
            active_groups[-1]['rows'].append(state)
        elif active_groups:
            active_groups[-1]['closed'] = True
    segments = []
    for group in active_groups:
        start, end = group['rows'][0]['time_ms'], group['rows'][-1]['time_ms']
        samples = [row for row in raw if start <= row['sample_time_ms'] <= end]
        biases = {tuple(row['bias_milli_raw']) for row in samples}
        segments.append({'first_last_active_ms': [start, end], 'status_samples': len(group['rows']),
                         'raw_samples_in_reported_interval': len(samples),
                         'bias_unique_count': len(biases), 'biases_milli_raw': sorted(biases),
                         'bias_freeze_assessment': 'OBSERVED_FROZEN' if len(biases) == 1 and end > start
                         else 'INSUFFICIENT_REPORTED_INTERVAL',
                         'scope': 'Only reported ACTIVE interval; 200ms status resolution'})
    unique = [row for row in raw if row['published']]
    count_steps = [(b['sample_count'] - a['sample_count']) & 0xffffffff
                   for a, b in zip(unique, unique[1:])]
    imu_by_stamp = {round(row['stamp'] * 1e9): row['gyro_z'] for row in topics['/imu/data_raw']}
    matched_errors = []
    unmatched = 0
    for row in unique:
        if not lo <= row['stamp_ns'] / 1e9 <= hi:
            continue
        match = next((imu_by_stamp.get(row['stamp_ns'] + delta) for delta in range(-1000, 1001)
                      if row['stamp_ns'] + delta in imu_by_stamp), None)
        if match is None:
            unmatched += 1
        else:
            expected = ((row['gyro_raw'][2] - row['bias_milli_raw'][2] / 1000.0)
                        / (row['gyro_sensitivity_x10'] / 10.0) * math.pi / 180)
            matched_errors.append(abs(match - expected))
    diagnostic = json.loads((run / 'motion.json').read_text())
    protocol = diagnostic['diagnostics_latest']['rosdemo_base/protocol']['values']
    errors = {key: int(protocol[key]) for key in (
        'host_crc_errors', 'host_version_errors', 'host_length_errors', 'rejected_ack',
        'malformed_messages', 'unexpected_messages', 'timestamp_regressions',
        'mcu_crc_errors', 'mcu_rx_overflow_packets', 'mcu_dropped_tx_frames')}
    source_interval = [row for row in unique if lo <= row['stamp_ns'] / 1e9 <= hi]
    raw_recomputed = [dict(row, stamp=row['stamp_ns'] / 1e9,
                           gyro_z=(row['gyro_raw'][2] - row['bias_milli_raw'][2] / 1000.0)
                           / (row['gyro_sensitivity_x10'] / 10.0) * math.pi / 180)
                      for row in unique]
    active_cmd = [row for row in cmd if nonzero[0]['stamp'] <= row['stamp'] <= final_zero['stamp']]
    changes = []
    previous = None
    for row in cmd:
        value = (row['vx'], row['wz'])
        if value != previous:
            changes.append({'stamp': row['stamp'], 'vx': value[0], 'wz': value[1]})
            previous = value
    tolerance = plan['initial_screen_tolerance_deg']
    approximate_reference = feedback.get('reference_quality') == 'APPROXIMATE_VISUAL_ESTIMATE'
    result = {
        'ground_reference_deg': actual,
        'ground_reference_uncertainty_deg': feedback['measurement_uncertainty_deg'],
        'reference_scope': ('Operator clarified angle was only roughly estimated by eye; nominal angle is not ground truth'
                            if approximate_reference else
                            'Operator visual alignment, not a surveyed angle or precision calibration'),
        'comparison_ros_interval_s': [lo, hi],
        'interval_method': 'First nonzero command minus 0.25s to final following zero plus 1s; includes all operator turn corrections and pauses',
        'angles_deg': angles,
        'errors_relative_to_ground_deg': {key: value - actual for key, value in angles.items()},
        'initial_screen_tolerance_deg': tolerance,
        'nominal_angle_comparisons_within_tolerance':
            {key: abs(value - actual) <= tolerance for key, value in angles.items()},
        'angle_screen_checks': {key: None if approximate_reference else abs(value - actual) <= tolerance
                               for key, value in angles.items()},
        'angle_screen_assessment': 'INCONCLUSIVE_APPROXIMATE_REFERENCE' if approximate_reference
                                   else 'INITIAL_VISUAL_REFERENCE_SCREEN_ONLY',
        'command_changes': changes,
        'command_direction_valid': command_direction_valid,
        'command_max_gap_s': max(b['stamp'] - a['stamp'] for a, b in zip(active_cmd, active_cmd[1:])),
        'reported_active_segments': segments,
        'source_count_nonunit_steps_entire_capture': sum(step != 1 for step in count_steps),
        'raw_ros_formula_matches_in_comparison_interval': len(matched_errors),
        'raw_ros_unmatched_in_comparison_interval': unmatched,
        'raw_ros_formula_max_abs_error_rad_s': max(matched_errors) if matched_errors else None,
        'raw_recomputed_integral_deg': math.degrees(integrate(raw_recomputed, 'gyro_z', lo, hi)),
        'temperature_comparison_interval_c': [min(row['temperature_millidegrees_c'] for row in source_interval) / 1000,
                                              max(row['temperature_millidegrees_c'] for row in source_interval) / 1000],
        'protocol_errors': errors,
        'parameters_modified': False,
        'precision_calibration_accepted': False,
        'note': 'One ground turn only. Bias may legitimately change in stationary pauses. Do not infer a universal scale correction from one turn.'}
    (run / 'ground_angle_analysis.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
