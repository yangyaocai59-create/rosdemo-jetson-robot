import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from two_frame_confirmation import TwoFrameConfirmer


START = 100_000_000_000


def frame(stamp, objects=None, **changes):
    message = {'status': 'ok', 'stamp_ns': stamp, 'image_width': 640,
               'image_height': 480, 'objects': objects if objects is not None else [
                   {'label': 'bottle', 'confidence': .35, 'depth_z_m': None,
                    'box_xyxy': [0, 10, 50, 100]}]}
    message.update(changes)
    return message


@pytest.fixture
def confirmer():
    result = TwoFrameConfirmer('bottle')
    result.reset('task-1', START)
    return result


def test_two_distinct_fresh_frames_confirm_only_once_and_snapshot(confirmer):
    first, second = frame(START), frame(START + 500_000_000)
    assert confirmer.update(first, START) is None
    result = confirmer.update(second, START + 500_000_000)
    assert (result.task_id, result.target_class) == ('task-1', 'bottle')
    assert (result.first_stamp_ns, result.second_stamp_ns) == (START, START + 500_000_000)
    first['objects'].clear()
    second['objects'][0]['box_xyxy'][0] = 23
    assert result.first_frame['objects'][0]['box_xyxy'][0] == 0
    assert result.second_detection['box_xyxy'][0] == 0
    assert confirmer.update(frame(START + 600_000_000), START + 600_000_000) is None
    assert confirmer.candidate_count == 2


def test_duplicates_and_late_frames_cannot_complete(confirmer):
    assert confirmer.update(frame(START + 100), START + 100) is None
    assert confirmer.update(frame(START + 100), START + 200) is None
    assert confirmer.last_reason == 'DUPLICATE_FRAME'
    assert confirmer.update(frame(START + 50), START + 200) is None
    assert confirmer.last_reason == 'OUT_OF_ORDER_FRAME'
    assert confirmer.update(frame(START + 201), START + 201) is not None


def test_healthy_empty_frame_does_not_erase_candidate(confirmer):
    confirmer.update(frame(START), START)
    confirmer.update(frame(START + 100_000_000, []), START + 100_000_000)
    assert confirmer.candidate_count == 1
    assert confirmer.update(frame(START + 500_000_000), START + 500_000_000) is not None


def test_timeout_restarts_first_frame_instead_of_combining_old_evidence(confirmer):
    confirmer.update(frame(START), START)
    assert confirmer.update(frame(START + 1_000_000_001), START + 1_000_000_001) is None
    assert confirmer.last_reason == 'WINDOW_EXPIRED'
    assert confirmer.update(frame(START + 1_100_000_000), START + 1_100_000_000) is not None


def test_first_frame_must_still_be_fresh_at_confirmation(confirmer):
    confirmer.update(frame(START), START)
    assert confirmer.update(frame(START + 900_000_000), START + 1_000_000_001) is None
    assert confirmer.last_reason == 'WINDOW_EXPIRED'


def test_stream_failure_clears_pending_and_delayed_old_frame_cannot_restore_it(confirmer):
    confirmer.update(frame(START + 1), START + 1)
    confirmer.update({'status': 'stale'}, START + 5)
    assert confirmer.candidate_count == 0
    confirmer.update(frame(START + 1), START + 6)
    assert confirmer.candidate_count == 0
    assert confirmer.update(frame(START + 7), START + 7) is None
    assert confirmer.update(frame(START + 8), START + 8) is not None


def test_pre_task_stale_and_future_frames_are_not_evidence(confirmer):
    for message, now in ((frame(START - 1), START),
                         (frame(START + 1), START),
                         (frame(START), START + 1_000_000_001)):
        assert confirmer.update(message, now) is None
        assert confirmer.last_reason == 'FRAME_STALE'
        assert confirmer.candidate_count == 0


def test_ros_clock_pause_and_receipt_delay_do_not_join_old_frames():
    received = [1_000_000_000]
    c = TwoFrameConfirmer('bottle', clock_ns=lambda: received[0])
    c.reset('task', START)
    assert c.update(frame(START), START + 100_000_000) is None
    # Distinct stamps alone cannot prove a live stream when ROS time is paused.
    received[0] += 50_000_000
    assert c.update(frame(START + 1), START + 100_000_000) is None
    assert c.last_reason == 'SOURCE_CLOCK_NOT_ADVANCING'
    assert c.candidate_count == 0
    assert c.update(frame(START + 200_000_000), START + 200_000_000) is None
    received[0] += 1_000_000_001
    assert c.update(frame(START + 300_000_000), START + 300_000_000) is None
    assert c.last_reason == 'WINDOW_EXPIRED'
    assert c.update(frame(START + 400_000_000), START + 400_000_000) is not None


@pytest.mark.parametrize('which', ['source', 'receipt'])
def test_regressing_clock_latches_until_explicit_new_task(which):
    received = [1_000_000_000]
    c = TwoFrameConfirmer('bottle', clock_ns=lambda: received[0])
    c.reset('task', START)
    c.update(frame(START + 100), START + 100)
    if which == 'source':
        c.update(frame(START + 50), START + 50)
    else:
        received[0] -= 1
        c.update(frame(START + 101), START + 101)
    assert c.last_reason == 'CLOCK_REGRESSED'
    assert c.candidate_count == 0
    received[0] += 1000
    assert c.update(frame(START + 200), START + 200) is None
    assert c.last_reason == 'CLOCK_REGRESSED'
    c.reset('next-task', START + 300)
    assert c.update(frame(START + 300), START + 300) is None
    assert c.update(frame(START + 301), START + 301) is not None


@pytest.mark.parametrize('box', [[-10, 2, 2, 3], [638, 478, 700, 500], [0, 0, 640, 480]])
def test_partial_edge_and_multiple_instances_without_depth_allowed(confirmer, box):
    item = {'label': 'bottle', 'confidence': .8, 'box_xyxy': box, 'depth_z_m': None}
    assert confirmer.update(frame(START, [item, copy.deepcopy(item)]), START) is None
    assert confirmer.update(frame(START + 1, [item, copy.deepcopy(item)]), START + 1) is not None


@pytest.mark.parametrize('box', [[-10, 0, 0, 20], [640, 0, 650, 20], [10, 10, 10, 30]])
def test_box_must_have_positive_intersection_with_image(confirmer, box):
    item = {'label': 'bottle', 'confidence': .8, 'box_xyxy': box}
    assert confirmer.update(frame(START, [item]), START) is None
    assert confirmer.last_reason == 'INVALID_BOX'
    assert confirmer.candidate_count == 0


def test_wrong_class_and_below_threshold_do_not_count(confirmer):
    item = {'label': 'apple', 'confidence': .9, 'box_xyxy': [10, 10, 20, 30]}
    confirmer.update(frame(START, [item]), START)
    assert confirmer.last_reason == 'WRONG_TARGET_CLASS'
    item.update(label='bottle', confidence=.349)
    confirmer.update(frame(START + 1, [item]), START + 1)
    assert confirmer.candidate_count == 0


def test_optional_malformed_depth_never_invalidates_visual_confirmation(confirmer):
    first = frame(START)
    second = frame(START + 1)
    first['objects'][0]['depth_z_m'] = float('nan')
    second['objects'][0]['depth_z_m'] = 'unavailable'
    assert confirmer.update(first, START) is None
    assert confirmer.update(second, START + 1) is not None


def test_reset_starts_new_task_and_discards_all_prior_evidence(confirmer):
    confirmer.update(frame(START), START)
    confirmer.reset('task-2', START + 100)
    assert confirmer.update(frame(START + 1), START + 100) is None
    assert confirmer.candidate_count == 0
    assert confirmer.update(frame(START + 101), START + 101) is None
    assert confirmer.update(frame(START + 102), START + 102).task_id == 'task-2'


@pytest.mark.parametrize('first_change,second_change', [
    ({'frame_id': 'camera_a'}, {'frame_id': 'camera_b'}),
    ({'detector_instance_id': 'instance-a'}, {'detector_instance_id': 'instance-b'}),
    ({}, {'detector_instance_id': 'instance-b'}),
    ({'detector_instance_id': 'instance-a'}, {}),
    ({'image_width': 640}, {'image_width': 320}),
])
def test_source_change_restarts_confirmation(confirmer, first_change, second_change):
    assert confirmer.update(frame(START, **first_change), START) is None
    assert confirmer.update(frame(START + 1, **second_change), START + 1) is None
    assert confirmer.last_reason == 'SOURCE_CHANGED'
    assert confirmer.candidate_count == 1
    result = confirmer.update(frame(START + 2, **second_change), START + 2)
    assert result is not None
    assert (result.first_stamp_ns, result.second_stamp_ns) == (START + 1, START + 2)


def test_empty_frame_from_other_source_also_invalidates_previous_candidate(confirmer):
    confirmer.update(frame(START, detector_instance_id='a'), START)
    confirmer.update(frame(START + 1, [], detector_instance_id='b'), START + 1)
    assert confirmer.candidate_count == 0
    assert confirmer.update(frame(START + 2, detector_instance_id='a'), START + 2) is None
    assert confirmer.update(frame(START + 3, detector_instance_id='a'), START + 3) is not None


@pytest.mark.parametrize('field,value', [('frame_id', ''), ('frame_id', None),
                                          ('detector_instance_id', ''),
                                          ('detector_instance_id', 42),
                                          ('detector_instance_id', 'x' * 257)])
def test_invalid_optional_source_identity_breaks_pending_candidate(confirmer, field, value):
    confirmer.update(frame(START), START)
    assert confirmer.update(frame(START + 1, **{field: value}), START + 1) is None
    assert confirmer.candidate_count == 0
    assert confirmer.update(frame(START + 2), START + 2) is None
    assert confirmer.update(frame(START + 3), START + 3) is not None
