#!/usr/bin/env python3
"""Read-only analysis of one completed exploration_monitor run and its bag."""
import argparse
import json
from pathlib import Path
import re
import sqlite3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    args = parser.parse_args()
    root = args.run
    trial = json.loads((root/'trial.json').read_text())
    rows = [json.loads(line) for line in (root/'trial.jsonl').open()]
    states = [r for r in rows if r['topic'] == '/exploration/state']
    log = (root/'launch.log').read_text()
    started = re.search(r'\[([0-9.]+)\] \[exploration_session\]: Exploration enabled', log)
    expired = re.search(r'\[([0-9.]+)\] \[exploration_session\]: Configured exploration time limit reached', log)
    maps = [r for r in rows if r['topic'] == '/map']
    cmd = trial['topics'].get('/cmd_vel', {})
    wheel = trial['topics'].get('/wheel/odometry', {})
    result = {
        'automatic_time_limit_reached': expired is not None,
        'start_to_auto_pause_s': float(expired[1])-float(started[1]) if started and expired else None,
        'automatic_pause_state': next((s for s in states if 'time limit' in s.get('reason', '')), None),
        'estimated_path_m': trial['topics'].get('/odom', {}).get('estimated_path_m'),
        'command_max_vx_wz': [cmd.get('max_abs_vx'), cmd.get('max_abs_wz')],
        'final_command_vx_wz': cmd.get('last_vx_wz'),
        'final_wheel_twist_vx_wz': wheel.get('last_vx_wz'),
        'first_map': maps[0] if maps else None,
        'last_map': trial.get('map'),
        'known_cell_increase': trial['map']['known_cells']-maps[0]['known_cells'] if maps else None,
        'planner_path_failures': log.count('failed to generate a valid path'),
        'navigator_goal_failures': log.count('Goal failed'),
        'navigator_goal_successes': log.count('Goal succeeded'),
        'status_timeout_messages': log.count('STATUS telemetry timeout'),
        'base_error_lines': [s for s in log.splitlines() if '[rosdemo_base_driver' in s and
                             ('[ERROR]' in s or '[FATAL]' in s)],
        'pause_reasons_observed': sorted({s.get('reason', '') for s in states if not s.get('enabled')}),
        'publishers': trial['publishers'],
        'diagnostics_latest': trial['latest_diagnostics'],
        'observer_error': trial.get('error'),
        'scope': 'Estimated motion and partial-map expansion only; not external distance truth, full coverage or saved-map localization acceptance.'}
    db = root/'rosbag/rosbag_0.db3'
    if db.exists() and (root/'rosbag/metadata.yaml').exists():
        con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
        result['bag_sqlite_check'] = con.execute('PRAGMA quick_check').fetchone()[0]
        result['bag_topic_counts'] = dict(con.execute('SELECT topics.name,count(*) FROM messages '
            'JOIN topics ON topics.id=messages.topic_id GROUP BY topic_id'))
        con.close()
    result['diagnostic_levels'] = {
        name: sorted({r['level'] for r in rows if r['topic'] == '/diagnostics' and r['name'] == name})
        for name in trial['latest_diagnostics']}
    (root/'analysis.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in
                     ('diagnostics_latest', 'bag_topic_counts', 'automatic_pause_state')}, indent=2))


if __name__ == '__main__':
    main()
