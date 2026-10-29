#!/usr/bin/env python3
"""Compare captured RAW v2 samples with ROS IMU messages, without hardware I/O."""

import argparse
import bisect
import json
import math
from pathlib import Path
import statistics


def read_jsonl(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream if line.strip()]


def integral(rows, value, timestamp):
    return sum((a[value] + b[value]) * 0.5 * (b[timestamp] - a[timestamp])
               for a, b in zip(rows, rows[1:]) if b[timestamp] > a[timestamp])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_dir', type=Path)
    args = parser.parse_args()
    run = args.run_dir
    summary = json.loads((run / 'static_600s.json').read_text())
    observer = read_jsonl(run / 'static_600s.jsonl')
    imu = [x for x in observer if x['topic'] == '/imu/data_raw']
    raw_all = read_jsonl(run / 'raw_v2_samples.jsonl')
    published = [x for x in raw_all if x['published']]
    if len(imu) < 2 or len(published) < 2:
        raise ValueError('Insufficient ROS or RAW v2 measurements')
    stamps = [x['stamp_ns'] for x in published]
    matches, unmatched, differences = [], 0, []
    for row in imu:
        target = round(row['stamp'] * 1e9)
        pos = bisect.bisect_left(stamps, target)
        candidates = [i for i in (pos - 1, pos) if 0 <= i < len(stamps)]
        i = min(candidates, key=lambda j: abs(stamps[j] - target))
        if abs(stamps[i] - target) > 1000:
            unmatched += 1
            continue
        matches.append(published[i])
        expected = ((published[i]['gyro_raw'][2] -
                     published[i]['bias_milli_raw'][2] / 1000.0) /
                    (published[i]['gyro_sensitivity_x10'] / 10.0) * math.pi / 180.0)
        differences.append(abs(row['gyro_z'] - expected))
    if not matches:
        raise ValueError('No matched RAW/ROS samples')
    first, last = matches[0], matches[-1]
    lo, hi = first['sample_time_ms'], last['sample_time_ms']
    # Test windows are shorter than a u32 wrap. Refuse reset/reordering rather
    # than splicing boots or integrating a non-contiguous source clock.
    if hi <= lo:
        raise ValueError('Source reset/wrap across this test: inspect manually')
    raw_window = [x for x in raw_all if lo <= x['sample_time_ms'] <= hi]
    unique, duplicates, duplicate_updates, regressions = [], 0, 0, 0
    for row in raw_window:
        if unique:
            prev = unique[-1]
            if (row['sample_time_ms'], row['sample_count']) == (
                    prev['sample_time_ms'], prev['sample_count']):
                duplicates += 1
                duplicate_updates += row['bias_milli_raw'] != prev['bias_milli_raw']
                continue
            if row['sample_time_ms'] <= prev['sample_time_ms']:
                regressions += 1
        unique.append(row)
    count_gaps = [((b['sample_count'] - a['sample_count']) & 0xffffffff)
                  for a, b in zip(unique, unique[1:])]
    time_gaps = [b['sample_time_ms'] - a['sample_time_ms']
                 for a, b in zip(unique, unique[1:])]
    for row in unique:
        row['t_s'] = (row['sample_time_ms'] - lo) / 1000.0
        row['computed_wz'] = ((row['gyro_raw'][2] - row['bias_milli_raw'][2] / 1000.0)
                              / (row['gyro_sensitivity_x10'] / 10.0)
                              * math.pi / 180.0)
    duration = (hi - lo) / 1000.0
    total_deg = math.degrees(integral(unique, 'computed_wz', 't_s'))
    minute_windows = []
    window_count = max(1, round(duration / 60.0))
    for index in range(window_count):
        # Include the millisecond tail in the last window, rather than label
        # a few samples beyond 600 s as an additional "minute" of testing.
        upper = duration + 0.001 if index == window_count - 1 else (index + 1) * 60
        part = [x for x in unique if index * 60 <= x['t_s'] < upper]
        if len(part) < 2:
            continue
        seconds = part[-1]['t_s'] - part[0]['t_s']
        degrees = math.degrees(integral(part, 'computed_wz', 't_s'))
        minute_windows.append({
            'minute': index + 1, 'samples': len(part), 'span_s': seconds,
            'integral_deg': degrees, 'drift_deg_min': degrees * 60 / seconds,
            'bias_start': part[0]['bias_milli_raw'], 'bias_end': part[-1]['bias_milli_raw'],
            'temperature_range_c': [min(x['temperature_millidegrees_c'] for x in part) / 1000,
                                    max(x['temperature_millidegrees_c'] for x in part) / 1000]})
    odom = summary['topics']['/odom']
    ros = summary['topics']['/imu/data_raw']
    result = {
        'reported_firmware': '0.17.0-imu-stationary-bias',
        'reference_commit': 'ef3d3606f3246bac870534692c3898b40dcf1404',
        'source_span_s': duration, 'raw_unique_samples': len(unique),
        'first_sample_time_ms': first['sample_time_ms'],
        'last_sample_time_ms': last['sample_time_ms'],
        'first_sample_count': first['sample_count'],
        'last_sample_count': last['sample_count'],
        'raw_source_hz': (len(unique) - 1) / duration,
        'raw_duplicate_frames': duplicates, 'duplicate_frames_with_bias_update': duplicate_updates,
        'source_regressions': regressions, 'max_source_gap_ms': max(time_gaps),
        'source_gaps_over_20ms': sum(x > 20 for x in time_gaps),
        'sample_count_missing': sum(x - 1 for x in count_gaps if 1 < x < 0x80000000),
        'sample_count_nonunit_steps': sum(x != 1 for x in count_gaps),
        'ros_imu_samples': len(imu), 'raw_ros_matches': len(matches),
        'unmatched_ros_messages': unmatched,
        'max_conversion_error_rad_s': max(differences),
        'bias_start_milli_raw': first['bias_milli_raw'],
        'bias_end_milli_raw': last['bias_milli_raw'],
        'bias_range_milli_raw': [[min(x['bias_milli_raw'][i] for x in unique),
                                  max(x['bias_milli_raw'][i] for x in unique)] for i in range(3)],
        'bias_changed_samples': sum(a['bias_milli_raw'] != b['bias_milli_raw']
                                    for a, b in zip(unique, unique[1:])),
        'gyro_raw_mean': [statistics.mean(x['gyro_raw'][i] for x in unique) for i in range(3)],
        'temperature_range_c': [min(x['temperature_millidegrees_c'] for x in unique) / 1000,
                                max(x['temperature_millidegrees_c'] for x in unique) / 1000],
        'states': sorted({x['state'] for x in unique}),
        'flags': sorted({x['flags'] for x in unique}),
        'max_read_errors': max(x['read_errors'] for x in unique),
        'max_consecutive_errors': max(x['consecutive_errors'] for x in unique),
        'raw_integral_deg': total_deg, 'raw_drift_deg_min': total_deg * 60 / duration,
        'ros_integral_deg': ros['gyro_integral_deg'],
        'ros_receive_gap_max_s': ros['received_max_gap_s'],
        'driver_receive_gap_max_s': max(
            (b['reception_ns'] - a['reception_ns']) / 1e9
            for a, b in zip(unique, unique[1:])),
        'ekf_yaw_delta_deg': odom.get('yaw_delta_deg'),
        'ekf_drift_deg_min': odom['yaw_delta_deg'] * 60 /
        ((odom['count'] - 1) / odom['stamp_hz']),
        'ekf_max_position_offset_m': odom['max_position_offset_m'],
        'joint_max_position_offset_rad': summary['topics']['/joint_states'].get(
            'max_abs_joint_position_offset_rad'),
        'cmd_vel_messages': summary['topics']['/cmd_vel']['count'],
        'publishers': summary['publishers'],
        'minute_windows': minute_windows,
        'threshold_deg_min': 1.0,
        'scope': 'ROS static acceptance only; no motion, temperature compensation, SLAM or navigation acceptance.',
    }
    result['static_drift_pass'] = abs(result['raw_drift_deg_min']) <= 1.0 and abs(
        result['ekf_drift_deg_min']) <= 1.0
    result['checks'] = {
        'complete_600s_window': 599 <= duration <= 601 and len(imu) >= 59000,
        'source_continuity': regressions == 0 and all(x == 1 for x in count_gaps)
        and max(time_gaps) <= 20,
        'raw_ros_conversion': unmatched == 0 and len(matches) == len(imu)
        and max(differences) < 1e-12,
        'ros_delivery_complete': len(unique) == len(imu) == len(matches)
        and len({x['sample_count'] for x in matches}) == len(imu),
        'imu_health': all(x['state'] == 2 and x['flags'] & 7 == 7 and
                         x['flags'] & 8 == 0 and x['read_errors'] == 0 and
                         x['consecutive_errors'] == 0 for x in unique),
        'stationary_wheels': result['joint_max_position_offset_rad'] == [0.0] * 4,
        'no_cmd_vel': result['cmd_vel_messages'] == 0,
        'single_odom_publisher': result['publishers']['/odom'] == ['/rosdemo_ekf'],
        'single_wheel_publisher': result['publishers']['/wheel/odometry'] ==
        ['/rosdemo_base_driver'],
        'static_drift': result['static_drift_pass'],
    }
    error_keys = ('host_crc_errors', 'host_version_errors', 'host_length_errors',
                  'rejected_ack', 'malformed_messages', 'unexpected_messages',
                  'timestamp_regressions', 'mcu_crc_errors',
                  'mcu_rx_overflow_packets', 'mcu_dropped_tx_frames')
    protocol_rows = [x for x in observer if x['topic'] == '/diagnostics'
                     and x['name'] == 'rosdemo_base/protocol']
    result['protocol_error_maxima'] = {
        k: max(int(x['values'].get(k, 0)) for x in protocol_rows) for k in error_keys}
    result['checks']['protocol_health'] = all(
        v == 0 for v in result['protocol_error_maxima'].values())
    result['ros_static_acceptance_pass'] = all(result['checks'].values())
    (run / 'analysis.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
