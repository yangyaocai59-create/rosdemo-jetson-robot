"""Offline checks for the unconnected two-frame evidence candidate."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import threading

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / 'camera'))

from camera.search_evidence_buffer import EvidenceBuffer
from camera.search_evidence_writer import save_evidence
from framework.policy import POLICY
from skills.two_frame_evidence import TwoFrameEvidenceSession


START = 100_000_000_000
IDENTITY = {'task_id': 'task-a', 'map_revision': 'map-rev-a',
            'sensor_session_id': 'camera-1', 'runtime_generation': 'runtime-1'}


def detection(stamp, objects=None):
    return {'status': 'ok', 'stamp_ns': stamp, 'frame_id': 'camera',
            'image_width': 64, 'image_height': 48, 'objects': objects if objects is not None else [
                {'label': 'bottle', 'confidence': .35, 'depth_z_m': None,
                 'box_xyxy': [0, 2, 10, 20]}]}


def raw_image(stamp):
    return SimpleNamespace(header=SimpleNamespace(
        stamp=SimpleNamespace(sec=stamp // 10**9, nanosec=stamp % 10**9), frame_id='camera'),
        width=64, height=48, step=192, encoding='rgb8', data=bytes(64 * 48 * 3))


def session():
    buffer = EvidenceBuffer()
    return TwoFrameEvidenceSession('task-a', 'map-rev-a', 'bottle', START, buffer,
                                   sensor_session_id='camera-1', runtime_generation='runtime-1'), buffer


def update(candidate, message, now):
    return candidate.update(message, now, **IDENTITY)


def receive(candidate, message, now, motion_state='unknown'):
    return candidate.receive_frame(message, now, motion_state=motion_state, **IDENTITY)


def claim(candidate, **overrides):
    return candidate.claim(**dict(IDENTITY, **overrides))


def test_two_frames_with_empty_intermediate_and_no_depth_save_exact_image(tmp_path):
    candidate, buffer = session()
    second = START + 200_000_000
    assert receive(candidate, raw_image(second), second, motion_state='moving')
    assert not update(candidate, detection(START), START)
    assert not update(candidate, detection(START + 100_000_000, []), START + 100_000_000)
    assert update(candidate, detection(second), second)
    # A later negative frame doesn't erase the historical confirmation; it also
    # does not become a fresh detection for another action.
    assert not update(candidate, detection(second + 1, []), second + 1)
    evidence, frame = claim(candidate)
    assert frame.stamp_ns == evidence.second_stamp_ns == second
    saved = save_evidence(tmp_path, evidence, frame)
    assert saved['depth_available'] is False and saved['position_status'] == 'unavailable'
    assert (Path(saved['saved']) / 'color.jpg').is_file()
    with pytest.raises(RuntimeError, match='already claimed'):
        claim(candidate)
    candidate.close()
    assert buffer.pin_status() == {}


def test_missing_image_can_arrive_but_not_be_replaced_by_latest():
    candidate, buffer = session()
    second = START + 50
    assert receive(candidate, raw_image(second + 1), second + 1)
    update(candidate, detection(START), START)
    assert update(candidate, detection(second), second)
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        claim(candidate)
    assert receive(candidate, raw_image(second), second)
    assert claim(candidate)[1].stamp_ns == second
    candidate.close()


def test_legacy_buffer_without_source_contract_is_rejected():
    class LegacyBuffer(EvidenceBuffer):
        def pin(self, stamps):
            return super().pin(stamps)
    with pytest.raises(TypeError, match='expected'):
        TwoFrameEvidenceSession('task-a', 'map-rev-a', 'bottle', START, LegacyBuffer(),
                                sensor_session_id='camera-1', runtime_generation='runtime-1')


def test_wrong_source_is_not_claimed_and_matching_late_image_can_arrive():
    candidate, _ = session()
    second = START + 50
    wrong = raw_image(second); wrong.header.frame_id = 'different-camera'
    assert receive(candidate, wrong, second)
    assert not update(candidate, detection(START), START)
    assert update(candidate, detection(second), second)
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        claim(candidate)
    assert receive(candidate, raw_image(second), second)
    assert claim(candidate)[1].frame_id == 'camera'
    candidate.close()


def test_injected_buffer_ignoring_expected_cannot_return_wrong_source():
    class IgnoringBuffer(EvidenceBuffer):
        def pin(self, stamps, *, expected):
            return super().pin(stamps)
    candidate = TwoFrameEvidenceSession('task-a', 'map-rev-a', 'bottle', START, IgnoringBuffer(),
                                        sensor_session_id='camera-1', runtime_generation='runtime-1')
    second = START + 50
    wrong = raw_image(second); wrong.header.frame_id = 'different-camera'
    assert receive(candidate, wrong, second)
    assert not update(candidate, detection(START), START)
    assert update(candidate, detection(second), second)
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        claim(candidate)
    candidate.close()


def test_absent_detection_identity_never_authorizes_claim():
    candidate, _ = session()
    second = START + 50
    assert receive(candidate, raw_image(second), second)
    first_detection, second_detection = detection(START), detection(second)
    del first_detection['frame_id']; del second_detection['frame_id']
    assert not update(candidate, first_detection, START)
    assert update(candidate, second_detection, second)
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        claim(candidate)
    candidate.close()


def test_duplicate_stale_and_disconnected_frames_do_not_authorize_claim():
    candidate, _ = session()
    assert not update(candidate, detection(START - 1), START)
    assert not update(candidate, detection(START), START)
    assert not update(candidate, detection(START), START + 1)
    assert not update(candidate, {'status': 'stale'}, START + 2)
    assert not update(candidate, detection(START + 3), START + 3)
    with pytest.raises(ValueError, match='not confirmed'):
        claim(candidate)
    assert update(candidate, detection(START + 4), START + 4)
    candidate.close()


def test_task_map_isolation_and_close_clears_pins():
    candidate, buffer = session()
    receive(candidate, raw_image(START + 1), START + 1)
    update(candidate, detection(START), START)
    update(candidate, detection(START + 1), START + 1)
    for task, revision in [('task-b', 'map-rev-a'), ('task-a', 'map-rev-b')]:
        with pytest.raises(ValueError, match='identity mismatch'):
            claim(candidate, task_id=task, map_revision=revision)
    candidate.close()
    assert buffer.pin_status() == {}
    with pytest.raises(RuntimeError, match='closed'):
        claim(candidate)
    with pytest.raises(RuntimeError, match='closed'):
        update(candidate, detection(START + 2), START + 2)
    other, _ = session()
    with pytest.raises(ValueError, match='not confirmed'):
        claim(other)


def test_unknown_or_strict_policy_is_not_silently_applied():
    policy = deepcopy(POLICY)
    policy['search']['recognition']['mode'] = 'strict'
    policy['search']['capture']['mode'] = 'strict'
    with pytest.raises(ValueError, match='unsupported effective visual policy'):
        TwoFrameEvidenceSession('t', 'm', 'bottle', START, EvidenceBuffer(), sensor_session_id='s', runtime_generation='g', policy=policy)
    with pytest.raises(ValueError, match='unsupported effective visual policy'):
        TwoFrameEvidenceSession('t', 'm', 'unknown', START, EvidenceBuffer(), sensor_session_id='s', runtime_generation='g')


def test_session_uses_resolved_two_frame_policy_not_legacy_count():
    policy = deepcopy(POLICY)
    policy['search']['confirmation_frames'] = 9  # Strict path only.
    candidate = TwoFrameEvidenceSession('t', 'm', 'bottle', START, EvidenceBuffer(), sensor_session_id='s', runtime_generation='g', policy=policy)
    ids={'task_id':'t','map_revision':'m','sensor_session_id':'s','runtime_generation':'g'}
    assert not candidate.update(detection(START), START, **ids)
    assert candidate.update(detection(START + 1), START + 1, **ids)


def test_stream_interrupt_closes_session_and_prevents_late_frame_reuse():
    candidate, old_buffer = session()
    assert not update(candidate, detection(START), START)
    candidate.stream_interrupted(**IDENTITY)
    assert candidate.last_reason == 'STREAM_INTERRUPTED'
    assert old_buffer.pin_status() == {}
    for action in (lambda: update(candidate, detection(START + 1), START + 1),
                   lambda: receive(candidate, raw_image(START + 1), START + 1),
                   lambda: claim(candidate)):
        with pytest.raises(RuntimeError, match='closed'):
            action()
    with pytest.raises(ValueError, match='already belongs'):
        TwoFrameEvidenceSession('task-a', 'map-rev-a', 'bottle', START, old_buffer,
                                sensor_session_id='camera-2', runtime_generation='runtime-1')
    new_buffer = EvidenceBuffer()
    new_session = TwoFrameEvidenceSession('task-a', 'map-rev-a', 'bottle', START + 1,
                                          new_buffer, sensor_session_id='camera-2',
                                          runtime_generation='runtime-1')
    new_identity = dict(IDENTITY, sensor_session_id='camera-2')
    with pytest.raises(ValueError, match='identity mismatch'):
        new_session.update(detection(START + 1), START + 1, **IDENTITY)
    with pytest.raises(ValueError, match='identity mismatch'):
        new_session.receive_frame(raw_image(START + 1), START + 1, **IDENTITY)
    assert not new_session.update(detection(START + 1), START + 1, **new_identity)
    assert new_session.update(detection(START + 2), START + 2, **new_identity)
    new_session.close()


def test_confirmed_pinned_evidence_survives_stream_loss_only_for_one_claim(tmp_path):
    candidate, buffer = session()
    second = START + 100
    assert receive(candidate, raw_image(second), second)
    assert not update(candidate, detection(START), START)
    assert update(candidate, detection(second), second)
    candidate.stream_interrupted(**IDENTITY)
    # Duplicate transport-loss notifications must not destroy pinned evidence.
    candidate.stream_interrupted(**IDENTITY)
    assert candidate.last_reason == 'STREAM_INTERRUPTED'
    with pytest.raises(RuntimeError, match='stream interrupted'):
        receive(candidate, raw_image(second + 1), second + 1)
    with pytest.raises(RuntimeError, match='stream interrupted'):
        update(candidate, detection(second + 1), second + 1)
    with pytest.raises(ValueError, match='identity mismatch'):
        claim(candidate, runtime_generation='new-runtime')
    evidence, frame = claim(candidate)
    assert frame.stamp_ns == evidence.second_stamp_ns == second
    saved = save_evidence(tmp_path, evidence, frame)
    assert (Path(saved['saved']) / 'color.jpg').is_file()
    with pytest.raises(RuntimeError, match='already claimed'):
        claim(candidate)
    candidate.close()
    assert buffer.pin_status() == {}
    with pytest.raises(RuntimeError, match='closed'):
        claim(candidate)


def test_stream_loss_does_not_allow_missing_image_to_arrive_late():
    candidate, buffer = session()
    second = START + 100
    assert not update(candidate, detection(START), START)
    assert update(candidate, detection(second), second)
    candidate.stream_interrupted(**IDENTITY)
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        claim(candidate)
    with pytest.raises(RuntimeError, match='stream interrupted'):
        receive(candidate, raw_image(second), second)
    with pytest.raises(ValueError, match='EVIDENCE_IMAGE_MISSING'):
        claim(candidate)
    candidate.close()
    assert buffer.pin_status() == {}


def test_stale_task_map_and_runtime_callbacks_do_not_mutate_confirmation():
    candidate, _ = session()
    for identity in (dict(IDENTITY, task_id='task-old'), dict(IDENTITY, map_revision='old-map'),
                     dict(IDENTITY, sensor_session_id='old-camera'),
                     dict(IDENTITY, runtime_generation='old-runtime')):
        with pytest.raises(ValueError, match='identity mismatch'):
            candidate.update(detection(START), START, **identity)
        with pytest.raises(ValueError, match='identity mismatch'):
            candidate.receive_frame(raw_image(START), START, **identity)
        with pytest.raises(ValueError, match='identity mismatch'):
            candidate.claim(**identity)
    assert not update(candidate, detection(START), START)
    assert update(candidate, detection(START + 1), START + 1)
    candidate.close()


def test_simultaneous_claims_have_exactly_one_winner():
    candidate, _ = session()
    receive(candidate, raw_image(START + 1), START + 1)
    update(candidate, detection(START), START)
    assert update(candidate, detection(START + 1), START + 1)
    barrier = threading.Barrier(3)
    results = []
    def worker():
        barrier.wait()
        try:
            claim(candidate)
            results.append('claimed')
        except RuntimeError:
            results.append('rejected')
    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:thread.start()
    barrier.wait()
    for thread in threads:thread.join(2)
    assert all(not thread.is_alive() for thread in threads)
    assert sorted(results) == ['claimed', 'rejected']
    candidate.close()
