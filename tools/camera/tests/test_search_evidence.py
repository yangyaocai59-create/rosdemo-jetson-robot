from types import SimpleNamespace as N
from copy import deepcopy
import json
from pathlib import Path
import sys
import threading

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from search_evidence_buffer import EvidenceBuffer
from search_evidence_writer import save_evidence


def image(stamp, color=12):
    return N(header=N(stamp=N(sec=stamp // 10**9, nanosec=stamp % 10**9), frame_id='camera'),
             encoding='rgb8', width=32, height=24, step=96, data=bytes([color] * 2304))


def confirmation(first, second):
    obj = {'label': 'bottle', 'confidence': .38, 'box_xyxy': [-2, 2, 8, 20], 'depth_z_m': None}
    def detection(stamp):
        return {'status': 'ok', 'stamp_ns': stamp, 'frame_id': 'camera',
                'image_width': 32, 'image_height': 24, 'objects': [obj]}
    return {'task_id': 'test-task', 'target_class': 'bottle', 'first_stamp_ns': first,
            'second_stamp_ns': second, 'confirmed_at_ns': second + 1,
            'first_detection': obj, 'second_detection': obj,
            'first_frame': detection(first), 'second_frame': detection(second)}


def test_pinned_image_survives_eviction_and_missing_depth(tmp_path):
    cache = EvidenceBuffer(capacity=2)
    first, second = 10_000_000_000, 10_100_000_000
    assert cache.receive(image(first, 12), first, 'moving')
    assert cache.receive(image(second, 50), second, 'moving')
    cache.pin([first, second])
    assert cache.receive(image(second + 100_000_000), second + 100_000_000)
    assert cache.receive(image(second + 200_000_000), second + 200_000_000)
    frame = cache.get_pinned([second, first])
    result = save_evidence(tmp_path, confirmation(first, second), frame)
    metadata = json.loads((Path(result['saved']) / 'metadata.json').read_text())
    assert metadata['source_stamp_ns'] == second
    assert metadata['depth_available'] is False
    assert metadata['map_target_position'] is None
    assert metadata['motion_state_at_capture'] == 'moving'
    assert cv2.imread(str(Path(result['saved']) / 'color.jpg')) is not None


def test_late_matching_image_and_first_frame_fallback():
    cache = EvidenceBuffer()
    first, second = 10_000_000_000, 10_100_000_000
    assert cache.receive(image(first), first)
    cache.pin([first, second])
    assert cache.get_pinned([second, first]).stamp_ns == first
    assert cache.receive(image(second), second + 100_000_000)
    assert cache.get_pinned([second, first]).stamp_ns == second
    cache.release()
    assert cache.get_pinned([second, first]) is None


def test_confirmation_metadata_selects_correct_source_and_late_frame():
    first, second = 10_000_000_000, 10_100_000_000
    evidence = confirmation(first, second)
    expected = {first: evidence['first_frame'], second: evidence['second_frame']}
    cache = EvidenceBuffer()
    wrong = image(second)
    wrong.header.frame_id = 'other_camera'
    assert cache.receive(image(first), first)
    assert cache.receive(wrong, second)
    cache.pin([first, second], expected=expected)
    assert cache.get_pinned([second, first]).stamp_ns == first
    assert cache.receive(image(second, 50), second + 1)
    selected = cache.get_pinned([second, first])
    assert selected.frame_id == 'camera' and selected.stamp_ns == second
    # Another stream arriving later cannot overwrite the confirmed source.
    assert cache.receive(wrong, second + 2)
    assert cache.get_pinned([second]).frame_id == 'camera'


def test_missing_source_identity_never_matches_in_production():
    first, second = 10_000_000_000, 10_100_000_000
    cache = EvidenceBuffer()
    cache.receive(image(first), first)
    metadata = {'image_width': 32, 'image_height': 24}
    cache.pin([first, second], expected={first: metadata, second: metadata})
    assert cache.get_pinned([first]) is None
    cache.receive(image(second), second)
    assert cache.get_pinned([second]) is None


def test_conflicting_images_for_same_identity_and_stamp_are_not_evidence():
    first, second = 10_000_000_000, 10_100_000_000
    evidence = confirmation(first, second)
    expected = {first: evidence['first_frame'], second: evidence['second_frame']}
    cache = EvidenceBuffer()
    cache.receive(image(first), first)
    cache.pin([first, second], expected=expected)
    assert cache.get_pinned([first]) is not None
    cache.receive(image(first, 99), first + 1)
    assert cache.get_pinned([first]) is None
    cache.receive(image(first), first + 2)
    assert cache.get_pinned([first]) is None
    cache.receive(image(second), second)
    assert cache.get_pinned([second]).stamp_ns == second


def test_legacy_pin_rejects_sources_with_same_stamp_even_if_late():
    first, second = 10_000_000_000, 10_100_000_000
    cache = EvidenceBuffer()
    cache.receive(image(first), first)
    cache.pin([first, second])
    wrong = image(first); wrong.header.frame_id = 'other_camera'
    cache.receive(wrong, first)
    assert cache.get_pinned([first]) is None
    cache.receive(image(first), first)
    assert cache.get_pinned([first]) is None


def test_conflicting_many_sources_remain_bounded_for_pinned_stamp():
    first, second = 10_000_000_000, 10_100_000_000
    evidence = confirmation(first, second)
    expected = {first: evidence['first_frame'], second: evidence['second_frame']}
    cache = EvidenceBuffer(capacity=3)
    cache.pin([first, second], expected=expected)
    for index in range(300):
        for color in (12, 99):
            message = image(first, color)
            message.header.frame_id = f'other-camera-{index}'
            cache.receive(message, first)
        assert len(cache._frames) <= 3
        assert len(cache._conflicts) <= 5  # cache plus the two expected keys
    # Once any source time is evicted we cannot establish which other source
    # identities have already used it. Fail closed, rather than accept a
    # potentially substituted late frame after the conflict set was pruned.
    assert not cache.receive(image(first), first)
    assert cache.get_pinned([first]) is None


def test_evicted_conflict_cannot_be_reintroduced_as_confirmed_image():
    first, second = 10_000_000_000, 10_100_000_000
    evidence = confirmation(first, second)
    expected = {first: evidence['first_frame'], second: evidence['second_frame']}
    cache = EvidenceBuffer(capacity=2)
    assert cache.receive(image(first, 12), first)
    assert cache.receive(image(first, 99), first + 1)
    assert cache.receive(image(second), second)
    assert cache.receive(image(second + 100_000_000), second + 100_000_000)
    assert not cache.receive(image(first, 12), second + 100_000_001)
    cache.pin([first, second], expected=expected)
    assert cache.get_pinned([first]) is None
    assert cache.get_pinned([second]).stamp_ns == second


def test_pinned_frame_survives_eviction_and_can_still_be_invalidated():
    first, second = 10_000_000_000, 10_100_000_000
    evidence = confirmation(first, second)
    expected = {first: evidence['first_frame'], second: evidence['second_frame']}
    cache = EvidenceBuffer(capacity=2)
    assert cache.receive(image(first), first)
    cache.pin([first, second], expected=expected)
    assert cache.receive(image(second), second)
    assert cache.receive(image(second + 100_000_000), second + 100_000_000)
    assert cache.get_pinned([first]) is not None
    assert cache.receive(image(first, 99), second + 100_000_001)
    assert cache.get_pinned([first]) is None


def test_fresh_rgb_readiness_and_pin_status():
    cache = EvidenceBuffer()
    first, second = 10_000_000_000, 10_100_000_000
    assert not cache.has_recent_frame(first)
    cache.pin([first, second])
    assert cache.pin_status() == {first: False, second: False}
    cache.receive(image(first), first)
    assert cache.has_recent_frame(first + 900_000_000)
    assert not cache.has_recent_frame(first + 1_100_000_000)
    assert cache.pin_status() == {first: True, second: False}


def test_receive_and_pin_concurrent_do_not_lose_matching_frame():
    first, second = 10_000_000_000, 10_100_000_000
    for _ in range(50):
        cache = EvidenceBuffer()
        gate = threading.Barrier(2)
        def receiver():
            gate.wait()
            cache.receive(image(second), second)
        thread = threading.Thread(target=receiver)
        thread.start()
        gate.wait()
        cache.pin([first, second])
        thread.join()
        assert cache.get_pinned([second]).stamp_ns == second


def test_missing_mismatch_and_write_failure_do_not_create_success(tmp_path, monkeypatch):
    first, second = 10_000_000_000, 10_100_000_000
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        save_evidence(tmp_path, confirmation(first, second), None)
    cache = EvidenceBuffer()
    cache.receive(image(first), first)
    cache.pin([first, second])
    frame = cache.get_pinned([first])
    wrong = confirmation(first, second)
    wrong['first_frame']['stamp_ns'] += 1
    with pytest.raises(ValueError, match='mismatch'):
        save_evidence(tmp_path, wrong, frame)
    monkeypatch.setattr(cv2, 'imwrite', lambda *args: False)
    with pytest.raises(RuntimeError, match='image write failed'):
        save_evidence(tmp_path, confirmation(first, second), frame)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('damage', ['duplicate_stamp', 'reverse_stamp', 'future_second',
                                   'other_target', 'missing_first', 'wrong_first_stamp',
                                   'other_camera', 'other_detector', 'geometry_change'])
def test_writer_checks_both_confirmation_frames_before_saving(tmp_path, damage):
    first, second = 10_000_000_000, 10_100_000_000
    evidence = deepcopy(confirmation(first, second))
    if damage == 'duplicate_stamp': evidence['first_stamp_ns'] = second
    elif damage == 'reverse_stamp': evidence['first_stamp_ns'], evidence['second_stamp_ns'] = second, first
    elif damage == 'future_second': evidence['confirmed_at_ns'] = first
    elif damage == 'other_target': evidence['first_detection']['label'] = 'cup'
    elif damage == 'missing_first': evidence['first_frame'] = None
    elif damage == 'wrong_first_stamp': evidence['first_frame']['stamp_ns'] += 1
    elif damage == 'other_camera': evidence['first_frame']['frame_id'] = 'other-camera'
    elif damage == 'other_detector': evidence['first_frame']['detector_instance_id'] = 'other-instance'
    elif damage == 'geometry_change': evidence['first_frame']['image_width'] = 33
    cache = EvidenceBuffer()
    assert cache.receive(image(second), second)
    cache.pin([first, second])
    with pytest.raises(ValueError, match='mismatch'):
        save_evidence(tmp_path, evidence, cache.get_pinned([second]))
    assert not list(tmp_path.iterdir())


def test_buffer_rejects_stale_or_bad_layout():
    cache = EvidenceBuffer(max_bytes=3000)
    msg = image(10_000_000_000)
    assert not cache.receive(msg, 14_000_000_000)
    msg.step = 1
    assert not cache.receive(msg, 10_000_000_000)


def test_nonfinite_depth_is_recorded_as_unavailable(tmp_path):
    first, second = 10_000_000_000, 10_100_000_000
    c = confirmation(first, second)
    c['first_detection']['depth_z_m'] = float('nan')
    c['second_detection'] = dict(c['second_detection'], depth_z_m=float('nan'))
    c['second_frame']['depth_spread_m'] = float('inf')
    cache = EvidenceBuffer()
    cache.receive(image(second), second)
    cache.pin([first, second])
    result = save_evidence(tmp_path, c, cache.get_pinned([second]))
    metadata = json.loads((Path(result['saved']) / 'metadata.json').read_text())
    assert metadata['depth_available'] is False
    assert metadata['target']['depth_z_m'] is None
    assert metadata['detections']['depth_spread_m'] is None
    assert result['target']['depth_z_m'] is None


def test_optional_map_position_requires_valid_depth_and_finite_map_coordinates(tmp_path):
    first, second = 10_000_000_000, 10_100_000_000
    cache = EvidenceBuffer()
    cache.receive(image(second), second)
    cache.pin([first, second])
    frame = cache.get_pinned([second])
    position = {'frame_id': 'map', 'x_m': 1., 'y_m': 2., 'z_m': .3, 'approximate': True}
    c = confirmation(first, second)
    missing = save_evidence(tmp_path, c, frame, map_target_position=position)
    assert missing['position_status'] == 'unavailable'
    assert missing['position_unavailable_reason'] == 'invalid_optional_map_position_or_source_depth'
    c['second_detection']['depth_z_m'] = .8
    result = save_evidence(tmp_path, c, frame, map_target_position=position)
    metadata = json.loads((Path(result['saved']) / 'metadata.json').read_text())
    assert result['position_status'] == 'estimated'
    assert metadata['map_target_position'] == position
    bad = dict(position, x_m=float('nan'))
    invalid = save_evidence(tmp_path, c, frame, map_target_position=bad)
    assert invalid['position_status'] == 'unavailable'
    assert invalid['map_target_position'] is None
