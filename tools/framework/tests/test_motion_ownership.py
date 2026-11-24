import subprocess
import sys
import json
import os
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.motion_ownership import MotionOwnership, OwnershipConflict


def test_cross_process_exclusion_and_crash_preserves_record(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('task-a', 'find_object')
    code = ("import sys; from framework.motion_ownership import MotionOwnership; "
            "MotionOwnership(sys.argv[1]).acquire('task-b','find_object')")
    tools = str(Path(__file__).resolve().parents[2])
    proc = subprocess.run([sys.executable, '-c', code, str(tmp_path)],
                          env={'PYTHONPATH': tools}, capture_output=True, text=True)
    assert proc.returncode != 0 and 'OwnershipConflict' in proc.stderr
    owner.close_without_release()  # simulate process exit, not a stop
    other = MotionOwnership(tmp_path)
    with pytest.raises(OwnershipConflict):
        other.acquire('task-b', 'find_object')
    with pytest.raises(OwnershipConflict):
        other.adopt_for_ack('task-b')
    other.adopt_for_ack('task-a')
    with pytest.raises(OwnershipConflict):
        other.release()
    assert other.inspect()['state'] == 'reserved'
    other.release(never_launched=True)
    assert other.inspect()['state'] == 'free'


def test_active_ownership_requires_stop_and_executor_exit(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('task-a', 'find_object')
    owner.update('active', 123)
    for kw in ({'never_launched': True}, {'confirmed_stopped': True}, {'group_gone': True}):
        with pytest.raises(OwnershipConflict):
            owner.release(**kw)
    owner.release(confirmed_stopped=True, group_gone=True)
    assert owner.inspect()['state'] == 'free'


def test_phase_cannot_regress_or_replace_recorded_process_group(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('task-a', 'find_object')
    owner.update('launching')
    with pytest.raises(OwnershipConflict):
        owner.update('preparing')
    owner.update('active', 123)
    for phase, group in [('preparing', None), ('launching', None), ('active', 456), ('active', None)]:
        with pytest.raises(OwnershipConflict):
            owner.update(phase, group)
    assert owner.inspect()['record']['process_group'] == 123
    with pytest.raises(OwnershipConflict):
        owner.release(never_launched=True)
    owner.release(confirmed_stopped=True, group_gone=True)


def test_truthy_stop_values_are_not_stop_proof(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('task-a', 'find_object')
    owner.update('active', 123)
    for kw in ({'confirmed_stopped': 'true', 'group_gone': True},
               {'confirmed_stopped': True, 'group_gone': 1}):
        with pytest.raises(OwnershipConflict):
            owner.release(**kw)
    assert owner.inspect()['state'] == 'reserved'
    owner.release(confirmed_stopped=True, group_gone=True)


def test_contradictory_preparing_record_cannot_be_adopted_or_released(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('task-a', 'find_object')
    record = json.loads(owner.record_path.read_text())
    record['process_group'] = 123
    owner.record_path.write_text(json.dumps(record))
    assert owner.inspect()['state'] == 'unreadable'
    with pytest.raises(OwnershipConflict):
        owner.release(never_launched=True)
    owner.close_without_release()
    other = MotionOwnership(tmp_path)
    with pytest.raises(OwnershipConflict):
        other.adopt_for_ack('task-a')
    assert other.inspect()['state'] == 'unreadable'


@pytest.mark.parametrize('operation', ['update', 'release', 'adopt'])
def test_replaced_held_lock_preserves_record_and_rejects_operation(tmp_path, operation):
    owner = MotionOwnership(tmp_path)
    owner.acquire('task-a', 'find_object')
    original = owner.record_path.read_bytes()
    owner.lock_path.unlink()
    owner.lock_path.touch()
    with pytest.raises(OwnershipConflict):
        if operation == 'update':
            owner.update('launching')
        elif operation == 'release':
            owner.release(never_launched=True)
        else:
            owner.adopt_for_ack('task-a')
    assert owner.record_path.read_bytes() == original
    owner.close_without_release()
    with pytest.raises(OwnershipConflict):
        MotionOwnership(tmp_path).acquire('task-b', 'find_object')


@pytest.mark.parametrize('kind', ['symlink', 'hardlink'])
def test_new_lock_refuses_symlink_or_multiple_links(tmp_path, kind):
    owner = MotionOwnership(tmp_path)
    foreign = tmp_path / 'foreign'
    foreign.write_text('preserve')
    if kind == 'symlink':
        owner.lock_path.symlink_to(foreign)
    else:
        os.link(foreign, owner.lock_path)
    with pytest.raises(OwnershipConflict):
        owner.acquire('task-a', 'find_object')
    assert foreign.read_text() == 'preserve'
    assert not owner.record_path.exists()


def test_lock_replacement_during_reservation_keeps_record_for_review(tmp_path, monkeypatch):
    import framework.motion_ownership as ownership_module
    owner = MotionOwnership(tmp_path)
    real_write = ownership_module.write_json

    def replace_after_write(path, value):
        real_write(path, value)
        owner.lock_path.unlink()
        owner.lock_path.touch()

    monkeypatch.setattr(ownership_module, 'write_json', replace_after_write)
    with pytest.raises(OwnershipConflict):
        owner.acquire('task-a', 'find_object')
    assert owner.handle is None
    assert owner.inspect()['record']['task_id'] == 'task-a'
