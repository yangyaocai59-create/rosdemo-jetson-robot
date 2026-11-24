import json
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.motion_ownership import MotionOwnership
from runtime.ownership_maintenance import release_preparing_orphan


def test_only_orphan_preparing_may_be_released_and_audited(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('orphan', 'find_object')
    owner.close_without_release()
    with pytest.raises(ValueError):
        release_preparing_orphan(tmp_path, 'orphan', False, [])
    (tmp_path/'manager.json').write_text(json.dumps({'current': {'id': 'orphan'}}))
    with pytest.raises(ValueError):
        release_preparing_orphan(tmp_path, 'orphan', True, [])
    assert owner.inspect()['state'] == 'reserved'
    (tmp_path/'manager.json').write_text(json.dumps({'current': None}))
    release_preparing_orphan(tmp_path, 'orphan', True, [])
    assert owner.inspect()['state'] == 'free'
    audit = json.loads((tmp_path/'ownership_maintenance.jsonl').read_text())
    assert audit['task_id'] == 'orphan' and audit['stop_evidence'] == 'operator_only'


def test_possible_launch_cannot_be_released_as_preparing_orphan(tmp_path):
    owner = MotionOwnership(tmp_path)
    owner.acquire('orphan', 'map_room')
    owner.update('launching')
    owner.close_without_release()
    with pytest.raises(ValueError):
        release_preparing_orphan(tmp_path, 'orphan', True, [])
    assert owner.inspect()['state'] == 'reserved'
