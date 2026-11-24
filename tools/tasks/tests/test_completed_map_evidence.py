"""Offline validation of map-handoff evidence, without starting services."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_environment
from server import Conflict, require_completed_map_evidence


@pytest.mark.parametrize('field', ['same_pose_confirmed', 'saved', 'stopped_verified'])
@pytest.mark.parametrize('invalid', [None, False, 'false', 'true', 1, 0, [], {}])
def test_only_explicit_true_is_positive_handoff_evidence(field, invalid):
    payload = {'same_pose_confirmed': True}
    result = {'saved': True, 'stopped_verified': True}
    (payload if field == 'same_pose_confirmed' else result)[field] = invalid
    with pytest.raises(Conflict):
        require_completed_map_evidence(payload, result)


def test_complete_boolean_handoff_is_accepted():
    assert require_completed_map_evidence(
        {'same_pose_confirmed': True}, {'saved': True, 'stopped_verified': True}) is None


@pytest.mark.parametrize('value', [None, False, 'false', 'true', 1, 0])
def test_cli_same_pose_rejects_unproven_freshness_before_writing(tmp_path, monkeypatch, value):
    saved = tmp_path / 'saved.json'
    saved.write_text(json.dumps({'pose_fresh_at_save': value}))
    output = tmp_path / 'output'
    monkeypatch.setattr(sys, 'argv', ['prepare_environment.py', '--saved', str(saved),
                                    '--same-pose', '--root', str(output)])
    with pytest.raises(ValueError, match='保存位置不新鲜'):
        prepare_environment.main()
    assert not output.exists()
