"""Status must not promote unknown historical stop/return facts to recovery."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_manager import Manager


@pytest.mark.parametrize('stop,returned,expected', [
    (True, False, True), (True, True, False), (True, None, False),
    (True, 'false', False), (True, 0, False), (False, False, False),
    ('true', False, False), (1, False, False), (None, False, False),
])
def test_recoverable_display_requires_explicit_stop_and_failed_return(tmp_path, stop, returned, expected):
    def no_spawn(*_args, **_kwargs):
        raise AssertionError('status must not launch a process')

    manager = Manager(tmp_path / 'state', tmp_path / 'photos', tmp_path / 'launcher', no_spawn)
    manager.current = {
        'id': 'task-test', 'task': 'find_object', 'state': 'finished',
        'directory': str(tmp_path / 'run'),
        'result': {'stopped_verified': stop, 'returned': returned,
                   'home': [0.0, 0.0, 0.0], 'map_sha256': 'a' * 64},
    }
    assert manager.status()['recoverable'] is expected


def test_recoverable_display_requires_explicit_return_field(tmp_path):
    manager = Manager(tmp_path / 'state', tmp_path / 'photos', tmp_path / 'launcher',
                      lambda *_a, **_k: (_ for _ in ()).throw(AssertionError('unexpected spawn')))
    manager.current = {
        'id': 'task-test', 'task': 'find_object', 'state': 'finished',
        'directory': str(tmp_path / 'run'),
        'result': {'stopped_verified': True, 'home': [0.0, 0.0, 0.0], 'map_sha256': 'a' * 64},
    }
    assert manager.status()['recoverable'] is False
