#!/usr/bin/env python3
"""Compare recorded opposite full turns without changing robot parameters."""

import argparse
import json
import math
from pathlib import Path

from analyze_ground_turn_trial import integrate, interpolate


def analyze_wheels(run, angle_analysis):
    lo, hi = angle_analysis['comparison_ros_interval_s']
    joints = []
    with (run / 'motion.jsonl').open() as stream:
        for line in stream:
            row = json.loads(line)
            if row['topic'] == '/joint_states':
                joints.append(row)
    data = [dict(row, **{f'q{i}': row['joint_position'][i] for i in range(4)},
                 **{f'v{i}': row['velocity'][i] for i in range(4)}) for row in joints]
    wheels = {}
    for i, name in enumerate(joints[0]['joint_names']):
        position = interpolate(data, f'q{i}', hi) - interpolate(data, f'q{i}', lo)
        velocity = integrate(data, f'v{i}', lo, hi)
        wheel = {'count_delta': position * 1560 / (2 * math.pi),
                 'velocity_integral_equivalent_counts': velocity * 1560 / (2 * math.pi),
                 'velocity_integral_vs_count_percent': (velocity - position) / abs(position) * 100}
        for label, start, end in (
                ('steady_middle', lo + 5, hi - 5),
                ('steady_early_10s', lo + 5, lo + 15),
                ('steady_late_10s', hi - 15, hi - 5)):
            wheel[label + '_mean_cps'] = integrate(data, f'v{i}', start, end) / (end - start) * 1560 / (2 * math.pi)
        wheels[name] = wheel
    counts = [wheels[name]['count_delta'] for name in joints[0]['joint_names']]
    numerator = ((counts[2] + counts[3]) - (counts[0] + counts[1])) / 2 * math.pi * .065 / 1560
    count_angle = math.degrees(numerator / .395)
    assert abs(count_angle - angle_analysis['angles_deg']['wheel_pose']) < 1e-6
    return {'wheels': wheels, 'independent_joint_count_yaw_deg': count_angle,
            'wheel_yaw_numerator_m': numerator}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('left', type=Path)
    parser.add_argument('right', type=Path)
    args = parser.parse_args()
    turns = {}
    for name, run in (('left', args.left), ('right', args.right)):
        analysis = json.loads((run / 'ground_angle_analysis.json').read_text())
        assert analysis['ground_reference_deg'] == (360 if name == 'left' else -360)
        wheel_check = analyze_wheels(run, analysis)
        numerator = abs(wheel_check['wheel_yaw_numerator_m'])
        turns[name] = {'source': str(run), 'operator_reference_deg': analysis['ground_reference_deg'],
                       'reference_uncertainty_deg': analysis['ground_reference_uncertainty_deg'],
                       'angles_deg': analysis['angles_deg'], 'initial_screen_checks': analysis['angle_screen_checks'],
                       'effective_track_candidate_m': numerator / (2 * math.pi),
                       'track_range_for_360_plus_minus_5_deg_m':
                       [numerator / math.radians(365), numerator / math.radians(355)],
                       'wheel_consistency': wheel_check}
    left, right = turns['left'], turns['right']
    mean = (left['effective_track_candidate_m'] + right['effective_track_candidate_m']) / 2
    ranges = [turn['track_range_for_360_plus_minus_5_deg_m'] for turn in turns.values()]
    result = {'turns': turns, 'original_effective_track_m': .395,
              'midpoint_candidate_m_not_applied': mean,
              'midpoint_predicted_magnitudes_deg': {
                  name: abs(turn['wheel_consistency']['wheel_yaw_numerator_m']) / mean * 180 / math.pi
                  for name, turn in turns.items()},
              'one_common_track_meets_both_5deg_screens': max(r[0] for r in ranges) <= min(r[1] for r in ranges),
              'source_derived_nominal_target_magnitude_cps': .2 * .210 / 2 * 1560 / (math.pi * .065),
              'target_provenance': 'Reference firmware v0.17.0 kinematics, 0.210m command track, 65mm diameter; actual per-wheel controller target/PWM was not captured.',
              'scope': 'One left and one right physical turn, operator-confirmed alignment but uncertainty unmeasured. Direction/surface/load/measurement variation unresolved.',
              'encoder_accuracy_proven': False,
              'encoder_accuracy_note': 'Count and velocity derive from the same encoder source; agreement checks conversion consistency and does not independently validate physical encoder accuracy.',
              'candidate_applied': False, 'precision_calibration_accepted': False}
    (args.right / 'turn_pair_analysis.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
