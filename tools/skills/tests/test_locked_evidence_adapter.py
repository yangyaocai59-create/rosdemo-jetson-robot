"""Isolated skill-contract tests; no ROS process, device or motion path."""
from pathlib import Path
from types import SimpleNamespace
import sys
import threading
import time

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / 'camera'))

from camera.search_evidence_buffer import EvidenceBuffer
from camera.search_evidence_writer import save_evidence
from framework.schema_v1 import validate_skill_result
from skills.locked_evidence_adapter import LockedEvidenceAdapter, VerifiedWrite
from skills.two_frame_evidence import TwoFrameEvidenceSession

START = 100_000_000_000
IDS = dict(task_id='task', map_revision='map', sensor_session_id='camera',
           runtime_generation='generation')


def setup_session():
    session = TwoFrameEvidenceSession('task', 'map', 'bottle', START, EvidenceBuffer(),
                                      sensor_session_id='camera', runtime_generation='generation')
    stamp = START + 1
    frame = SimpleNamespace(header=SimpleNamespace(frame_id='camera',
        stamp=SimpleNamespace(sec=stamp // 10**9, nanosec=stamp % 10**9)),
        width=64, height=48, step=192, encoding='rgb8', data=bytes(64 * 48 * 3))
    assert session.receive_frame(frame, stamp, **IDS)
    def detection(at):
        return {'status': 'ok', 'stamp_ns': at, 'frame_id': 'camera',
                'image_width': 64, 'image_height': 48,
                'objects': [{'label': 'bottle', 'confidence': .35, 'depth_z_m': None,
                             'box_xyxy': [0, 2, 10, 20]}]}
    assert not session.update(detection(START), START, **IDS)
    assert session.update(detection(stamp), stamp, **IDS)
    return session, stamp


def request(**changes):
    return dict({'schema_version': 1, 'task_id': 'task', 'skill_id': 'capture_evidence',
                 'invocation_id': 'invocation', 'map_revision': 'map',
                 'deadline': time.monotonic() + 10,
                 'typed_parameters': {'observation_id': 'obs'}}, **changes)


def adapter(session, writer, *, is_current=lambda _: True, is_stopped=lambda _: True):
    return LockedEvidenceAdapter(session, 'obs', is_current=is_current,
                                 is_stopped=is_stopped, writer=writer)


def test_exact_previously_confirmed_image_saved_without_depth_or_center(tmp_path):
    session, stamp = setup_session()
    def write(confirmation, frame, cancel):
        saved = save_evidence(tmp_path, confirmation, frame)
        assert saved['depth_available'] is False
        assert (Path(saved['saved']) / 'color.jpg').is_file()
        return VerifiedWrite('artifact-1', frame.stamp_ns, True)
    skill = adapter(session, write)
    result = skill(request(), threading.Event())
    validate_skill_result(result)
    assert result['outcome'] == 'succeeded'
    assert result['evidence']['source_stamp_ns'] == stamp
    assert result['stopped_verified'] is None  # trusted coordinator owns this proof
    with pytest.raises(RuntimeError, match='already started'):
        skill(request(invocation_id='new'), threading.Event())


@pytest.mark.parametrize('change', [dict(task_id='other'), dict(map_revision='other'),
                                     dict(typed_parameters={'observation_id': 'other'})])
def test_wrong_context_cannot_consume_claim(change):
    session, _ = setup_session()
    skill = adapter(session, lambda confirmation, frame, cancel: VerifiedWrite('a', frame.stamp_ns, True))
    with pytest.raises(ValueError, match='identity mismatch'):
        skill(request(**change), threading.Event())
    assert skill(request(), threading.Event())['outcome'] == 'succeeded'


@pytest.mark.parametrize('blocked', ['current', 'stop'])
def test_unverified_context_or_stop_prevents_writer(blocked):
    session, _ = setup_session()
    calls = []
    skill = adapter(session, lambda *args: calls.append(args),
                    is_current=lambda _: blocked != 'current',
                    is_stopped=lambda _: blocked != 'stop')
    result = skill(request(), threading.Event())
    assert result['code'] == 'CONTEXT_OR_STOP_UNCONFIRMED'
    assert not calls


def test_cancel_during_write_does_not_publish_success_or_retry():
    session, _ = setup_session()
    entered, release, cancel = threading.Event(), threading.Event(), threading.Event()
    results = []
    def writer(confirmation, frame, event):
        entered.set()
        assert release.wait(2)
        return VerifiedWrite('orphan', frame.stamp_ns, True)
    skill = adapter(session, writer)
    worker = threading.Thread(target=lambda: results.append(skill(request(), cancel)))
    worker.start()
    assert entered.wait(2)
    cancel.set()
    assert worker.is_alive()  # cancellation is not termination proof
    release.set()
    worker.join(2)
    assert results[0]['outcome'] == 'interrupted'
    assert results[0]['code'] == 'WRITE_OUTCOME_DISCARDED'
    assert 'artifact_id' not in results[0]['evidence']
    with pytest.raises(RuntimeError, match='already started'):
        skill(request(invocation_id='another'), threading.Event())


def test_changed_context_after_write_and_wrong_receipt_rejected():
    session, _ = setup_session()
    current = [True]
    def writer(confirmation, frame, cancel):
        current[0] = False
        return VerifiedWrite('orphan', frame.stamp_ns, True)
    assert adapter(session, writer, is_current=lambda _: current[0])(
        request(), threading.Event())['code'] == 'CONTEXT_OR_STOP_UNCONFIRMED'
    session, _ = setup_session()
    assert adapter(session, lambda c, f, e: VerifiedWrite('a', f.stamp_ns + 1, True))(
        request(), threading.Event())['code'] == 'WRITE_RECEIPT_INVALID'


def test_expired_before_and_after_write_are_not_success():
    session, _ = setup_session()
    called = []
    skill = adapter(session, lambda *args: called.append(True))
    assert skill(request(deadline=time.monotonic() - 1), threading.Event())['outcome'] == 'cancelled'
    assert not called
    session, _ = setup_session()
    clock = [1.0]
    def writer(confirmation, frame, cancel):
        clock[0] = 3.0
        return VerifiedWrite('orphan', frame.stamp_ns, True)
    skill = LockedEvidenceAdapter(session, 'obs', is_current=lambda _: True,
                                  is_stopped=lambda _: True, writer=writer, clock=lambda: clock[0])
    assert skill(request(deadline=2.0), threading.Event())['code'] == 'WRITE_OUTCOME_DISCARDED'
