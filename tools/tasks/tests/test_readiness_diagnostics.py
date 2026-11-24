import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.readiness_diagnostics import receipt_snapshot, record_failed_check


def test_snapshot_records_missing_and_actual_ages():
    result = receipt_snapshot({'state': (8.0, object()), 'scan': (9.5, object())}, 10.0)
    assert result['state'] == {'receive_age_s': 2.0, 'fresh_limit_s': 1.6, 'received': True}
    assert result['scan']['receive_age_s'] == .5
    assert result['wheels']['receive_age_s'] is None


def test_failed_history_is_bounded_and_does_not_capture_payloads(tmp_path):
    path = tmp_path / 'readiness.json'
    record_failed_check(path, {'ready': True})
    assert not path.exists()
    for index in range(4):
        record_failed_check(path, {'ready': False, 'task': 'find_object',
                                  'checked_unix_s': index, 'issues': ['stale'],
                                  'receipt_at_gate': {'state': {'receive_age_s': 2}},
                                  'access_token': 'not-recorded'}, capacity=2)
    rows = json.loads(path.read_text())
    assert [r['checked_unix_s'] for r in rows] == [2, 3]
    assert 'not-recorded' not in path.read_text()
    record_failed_check(tmp_path / 'is_dir', {'ready': False})


def test_corrupt_history_is_preserved_and_invalid_capacity_does_not_write(tmp_path):
    path = tmp_path / 'readiness.json'
    for raw in ('{broken', '{"wrong": "shape"}'):
        path.write_text(raw)
        record_failed_check(path, {'ready': False, 'issues': ['stale']})
        assert path.read_text() == raw
    path.unlink()
    for capacity in (0, -1, True, 1001):
        record_failed_check(path, {'ready': False}, capacity=capacity)
        assert not path.exists()
