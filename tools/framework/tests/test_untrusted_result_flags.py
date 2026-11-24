"""Presentation must never turn truthy malformed evidence into stop or success."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.contracts import classify
from framework.result_contract import normalize, validate_terminal
from framework.task_summary import summary
from tasks.mapping_adapter import outcome as map_outcome
from camera.search_result import describe, render


@pytest.mark.parametrize('bad', ['false', 'true', 1, -1, [], {'value': True}, None])
def test_invalid_stop_is_never_confirmed(bad):
    result = {'stopped_verified': bad, 'returned': True, 'saved': True,
              'mapping_complete': True, 'photo': {'saved': '/tmp/frame.jpg'}}
    assert classify(None, stopped=bad)['code'] == 'STOP_UNVERIFIED'
    normalized = normalize(result, 'map_room')
    assert normalized['failure']['code'] == 'STOP_UNVERIFIED'
    assert normalized['capabilities_result']['stopped_verified'] is None
    assert map_outcome(result)['code'] == 'stop_unverified'
    assert describe(result)['code'] == 'stop_unverified'
    assert '停车：尚未确认' in render(result, Path('/tmp/no-access'))
    receipt = summary({'task': 'map_room', 'state': 'finished', 'result': result})
    assert '现场确认车辆停止' in receipt['next_step']
    assert not receipt['lifecycle']['automatic_stop_verified']


@pytest.mark.parametrize('bad', ['false', 'true', 1, -1, [], {'value': True}, None])
def test_invalid_return_is_never_confirmed(bad):
    result = {'stopped_verified': True, 'returned': bad, 'saved': True,
              'mapping_complete': True, 'photo': {'saved': '/tmp/frame.jpg'}}
    normalized = normalize(result, 'map_room')
    assert normalized['failure']['code'] == 'RETURN_INCOMPLETE'
    assert normalized['capabilities_result']['returned'] is None
    assert map_outcome(result)['code'] == 'return_failed'
    assert describe(result)['code'] == 'incomplete'
    assert '返航：未完成' in render(result, Path('/tmp/no-access'))
    receipt = summary({'task': 'map_room', 'state': 'finished', 'result': result})
    assert '返航未完成' in receipt['next_step']


@pytest.mark.parametrize('field', ['saved', 'mapping_complete'])
@pytest.mark.parametrize('bad', ['false', 'true', 1, None])
def test_invalid_mapping_facts_are_not_success(field, bad):
    result = {'stopped_verified': True, 'returned': True, 'saved': True,
              'mapping_complete': True}
    result[field] = bad
    assert map_outcome(result)['code'] != 'success'
    normalized = normalize(result, 'map_room')
    assert normalized['capabilities_result']['map_saved' if field == 'saved' else field] is None
    assert normalized['failure']['code'] != 'NONE'
    if bad is not None:
        with pytest.raises(ValueError):
            validate_terminal(result)


def test_string_operator_ack_is_not_a_real_acknowledgement():
    receipt = summary({'task': 'find_object', 'state': 'finished',
                       'operator_stop_ack': 'false', 'cancel_requested': 'false',
                       'result': {'stopped_verified': False}})
    assert '现场确认车辆停止' in receipt['next_step']
    assert receipt['lifecycle']['operator_stop_ack'] is False
    assert receipt['lifecycle']['cancel_requested'] is False
