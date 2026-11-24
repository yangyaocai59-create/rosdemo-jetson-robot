"""Only temp files and fake preflight: no ROS, devices, or real executor."""
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_manager as tm


@pytest.mark.parametrize('damage', [
    'missing_record', 'unreadable_record', 'different_task', 'active_phase',
    'launching_phase', 'missing_handle', 'closed_handle', 'different_handle_task', 'different_token',
])
def test_revoke_fails_closed_when_preflight_lease_is_not_proven(tmp_path, damage):
    entered, release = threading.Event(), threading.Event()
    errors = []

    def preflight(_):
        entered.set()
        assert release.wait(5)
        return {'ready': False, 'issues': ['fake preflight']}

    def deny_spawn(*_args, **_kwargs):
        pytest.fail('no executor may be launched by this test')

    m = tm.Manager(tmp_path / 'state', tmp_path / 'photos', tmp_path / 'launcher',
                   preflight=preflight, spawn=deny_spawn)
    payload = {'task': 'find_bottle', 'allow_motion': True, 'request_id': 'preparing-request'}

    def start():
        try:
            m.start(payload)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=start)
    thread.start()
    original_record = None
    original_handle = None
    original_task_id = None
    original_reservation = None
    try:
        assert entered.wait(5)
        path = m.motion_ownership.record_path
        original_record = path.read_bytes()
        original_handle = m.motion_ownership.handle
        original_task_id = m.motion_ownership.task_id
        original_reservation = m.preparation_reservation
        if damage == 'missing_record':
            path.unlink()
        elif damage == 'unreadable_record':
            path.write_text('{')
        elif damage in ('different_task', 'active_phase', 'launching_phase'):
            record = json.loads(original_record)
            if damage == 'different_task':
                record['task_id'] = 'some-other-task'
            else:
                record['phase'] = damage.removesuffix('_phase')
            path.write_text(json.dumps(record))
        elif damage == 'missing_handle':
            m.motion_ownership.handle = None
        elif damage == 'closed_handle':
            m.motion_ownership.handle = SimpleNamespace(closed=True)
        elif damage == 'different_handle_task':
            m.motion_ownership.task_id = 'some-other-task'
        else:
            m.preparation_reservation = (threading.Event(), original_reservation[1])

        with pytest.raises(tm.PreparationPending):
            m.revoke_unaccepted_request('different-request')
        assert 'different-request' not in m.revoked_requests
    finally:
        if original_record is not None:
            m.motion_ownership.record_path.write_bytes(original_record)
            m.motion_ownership.handle = original_handle
            m.motion_ownership.task_id = original_task_id
            m.preparation_reservation = original_reservation
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], tm.Conflict)
    assert m.motion_ownership.inspect()['state'] == 'free'


def test_residual_handle_without_reservation_cannot_prove_revoke(tmp_path):
    m = tm.Manager(tmp_path / 'state', tmp_path / 'photos', tmp_path / 'launcher',
                   spawn=lambda *_args, **_kwargs: pytest.fail('unexpected executor'))
    m.motion_ownership.acquire('residual-task', 'find_bottle')
    try:
        # Simulate a missing disk record even though this manager still holds
        # a lock; a dangling handle must never count as proof of a clean state.
        m.motion_ownership.record_path.unlink()
        assert m.motion_ownership.inspect()['state'] == 'free'
        with pytest.raises(tm.PreparationPending):
            m.revoke_unaccepted_request('different-request')
        assert 'different-request' not in m.revoked_requests
    finally:
        m.motion_ownership.close_without_release()
