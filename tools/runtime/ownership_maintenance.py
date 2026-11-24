#!/usr/bin/env python3
"""Recover only an orphaned *preparing* lease after explicit stop verification.

This tool cannot inspect arbitrary ROS publishers or prove the vehicle stopped.
It deliberately cannot release an owner for which launch may have begun.
"""
import argparse
import fcntl
import json
import os
import sys
import time
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from framework.motion_ownership import MotionOwnership
from framework.persistence import append_json


def release_preparing_orphan(root, task_id, confirmed, legacy_paths):
    if confirmed is not True:
        raise ValueError('须先由现场人员确认已停车，且所有旧遥控和任务均已退出')
    owner = MotionOwnership(root)
    owner.adopt_for_ack(task_id)  # exclusive lock; fails if live manager owns it
    try:
        record = owner.inspect()['record']
        if record.get('phase') != 'preparing' or record.get('process_group') is not None:
            raise ValueError('可能已经启动执行器；不能按准备期孤儿记录处理')
        try:
            state = json.loads((Path(root) / 'manager.json').read_text())
        except FileNotFoundError:
            state = {'current': None}
        if not isinstance(state, dict) or 'current' not in state:
            raise ValueError('任务状态不可读；保留运动所有权')
        current = state['current']
        if current is not None and not isinstance(current, dict):
            raise ValueError('任务状态格式无效；保留运动所有权')
        if current and current.get('id') == task_id:
            raise ValueError('任务记录仍在，请通过正常停车确认入口处理')
        with ExitStack() as stack:
            for path in legacy_paths:
                try: handle = stack.enter_context(Path(path).open('r'))
                except FileNotFoundError: continue
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            append_json(Path(root) / 'ownership_maintenance.jsonl', {
                'event': 'preparing_orphan_operator_release', 'task_id': task_id,
                'unix_s': time.time(), 'operator_stop_confirmed': True,
                'stop_evidence': 'operator_only', 'record': record})
            owner.release(never_launched=True)
    finally:
        owner.close_without_release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('inspect', 'release-preparing-orphan'))
    parser.add_argument('--task-id')
    parser.add_argument('--confirm-stopped-and-old-controllers-exited', action='store_true')
    args = parser.parse_args()
    root = Path.home() / 'rosdemo_tasks'
    if args.action == 'inspect':
        print(json.dumps(MotionOwnership(root).inspect(), ensure_ascii=False, indent=2))
        return
    if not args.task_id:
        parser.error('需要 --task-id')
    paths = (Path('/tmp') / f'rosdemo-object-search-{os.getuid()}.lock',
             Path.home() / 'rosdemo_room_sessions/launch.lock')
    release_preparing_orphan(root, args.task_id, args.confirm_stopped_and_old_controllers_exited, paths)
    print('已记录人工确认并释放准备期孤儿占用；这不是传感器停车证明。')


if __name__ == '__main__':
    main()
