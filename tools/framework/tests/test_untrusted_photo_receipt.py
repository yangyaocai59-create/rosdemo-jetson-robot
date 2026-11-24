"""A malformed historical receipt cannot prove that a photo was saved."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.result_contract import capture_confirmation, normalize, photo_saved_fact, validate_terminal
from framework.lifecycle import project_task
from framework.task_summary import summary
from camera.search_result import describe, render


@pytest.mark.parametrize('value', [True, 1, 3.14, ['a.jpg'], {'path': 'a.jpg'}, '  ', 'x' * 4097])
def test_bad_saved_value_is_unknown_and_cannot_make_a_success(value):
    result = {'stopped_verified': True, 'returned': True,
              'photo': {'saved': value, 'capture_mode': 'visual_evidence',
                        'confirmation_rule': 'two_distinct_frames'},
              'perception_result': {'target_confirmed': True}}
    assert photo_saved_fact(result) is None
    assert capture_confirmation(result) is None
    receipt = normalize(result, 'find_object')
    assert receipt['capabilities_result']['photo_saved'] is None
    assert receipt['failure']['code'] == 'CAPTURE_FAILED'
    task = {'state': 'finished', 'task': 'find_object', 'result': result}
    assert project_task(task)['state'] != 'SUCCEEDED'
    assert describe(result)['code'] != 'success'
    assert '本轮没有确认照片' in render(result, Path('/tmp/unused'))
    assert '可查看本轮照片' not in summary(task)['next_step']
    with pytest.raises(ValueError):
        validate_terminal(result)


@pytest.mark.parametrize('value', [True, 'not-a-photo-object', ['a.jpg']])
def test_bad_photo_container_does_not_crash_reporting(value):
    result = {'stopped_verified': True, 'returned': True, 'photo': value,
              'perception_result': {'target_confirmed': True}}
    assert photo_saved_fact(result) is None
    assert capture_confirmation(result) is None
    assert normalize(result, 'find_object')['failure']['code'] == 'CAPTURE_FAILED'
    assert describe(result)['code'] == 'capture_failed'
    assert '照片' in summary({'state': 'finished', 'task': 'find_object', 'result': result})['explanation']


def test_valid_path_is_only_a_reported_fact_not_a_disk_check():
    result = {'photo': {'saved': '/this/need/not/exist.jpg', 'capture_mode': 'visual_evidence',
                        'confirmation_rule': 'two_distinct_frames'},
              'perception_result': {'target_confirmed': True}}
    assert photo_saved_fact(result) is True
    assert capture_confirmation(result) is True
