"""Fake navigation and temporary files only; no ROS, publishers or devices."""
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / 'camera'))

from camera.search_evidence_buffer import EvidenceBuffer
from camera.search_evidence_writer import save_evidence
from skills.evidence_after_navigation import EvidenceAfterNavigation
from skills.navigation_goal import NavigationGoalLedger
from skills.two_frame_evidence import TwoFrameEvidenceSession
from skills.verified_evidence_writer import VerifiedEvidenceWriter

START = 100_000_000_000
IDS = dict(task_id='task', map_revision='map', sensor_session_id='camera', runtime_generation='generation')


def setup_flow(tmp_path, *, is_stopped=lambda _: True, is_current=lambda _: True, save=save_evidence):
    session = TwoFrameEvidenceSession('task', 'map', 'bottle', START, EvidenceBuffer(),
                                      sensor_session_id='camera', runtime_generation='generation')
    stamp = START + 1
    frame = SimpleNamespace(header=SimpleNamespace(frame_id='camera',
        stamp=SimpleNamespace(sec=stamp // 10**9, nanosec=stamp % 10**9)),
        width=64, height=48, step=192, encoding='rgb8', data=bytes(64 * 48 * 3))
    assert session.receive_frame(frame, stamp, **IDS)
    def detection(t):
        return {'status':'ok', 'stamp_ns':t, 'frame_id':'camera', 'image_width':64,
                'image_height':48, 'objects':[{'label':'bottle', 'confidence':.35,
                  'depth_z_m':None, 'box_xyxy':[0,2,10,20]}]}
    assert not session.update(detection(START), START, **IDS)
    assert session.update(detection(stamp), stamp, **IDS)
    ledger = NavigationGoalLedger()
    ledger.begin('task', 'nav', 'uuid')
    ledger.submission_result('task', 'nav', 'uuid', True)
    writer = VerifiedEvidenceWriter(tmp_path, save=save)
    flow = EvidenceAfterNavigation(ledger, session, 'obs', invocation_id='nav',
                                   goal_id='uuid', is_current=is_current,
                                   is_stopped=is_stopped, writer=writer)
    req = {'schema_version':1, 'task_id':'task', 'skill_id':'capture_evidence',
           'invocation_id':'capture', 'map_revision':'map', 'deadline':time.monotonic()+10,
           'typed_parameters':{'observation_id':'obs'}}
    return flow, ledger, req, stamp


def test_two_distinct_frames_terminal_and_stop_gate_photo_without_depth_or_center(tmp_path):
    flow, ledger, req, stamp = setup_flow(tmp_path)
    cancel = threading.Event()
    assert flow.confirmed(cancel) == {'action':'cancel_exact_goal', 'task_id':'task',
                                     'invocation_id':'nav', 'goal_id':'uuid'}
    assert ledger.cancel_result('task','nav','uuid',True)
    with pytest.raises(RuntimeError, match='terminal'):
        flow.capture(req, cancel)
    assert not list(tmp_path.iterdir())
    assert ledger.terminal('task','nav','uuid',5)
    result = flow.capture(req, cancel)
    assert result['outcome'] == 'succeeded' and result['evidence']['source_stamp_ns'] == stamp
    directory = tmp_path / result['evidence']['artifact_id']
    meta = json.loads((directory/'metadata.json').read_text())
    assert meta['depth_available'] is False and meta['target']['box_xyxy'] == [0,2,10,20]
    with pytest.raises(RuntimeError, match='already claimed'):
        flow.capture(req, cancel)


def test_goal_finishes_before_confirmation_no_spurious_cancel(tmp_path):
    flow, ledger, req, _ = setup_flow(tmp_path)
    assert ledger.terminal('task','nav','uuid',4)
    cancel = threading.Event()
    assert flow.confirmed(cancel)['action'] == 'navigation_already_terminal'
    assert flow.capture(req,cancel)['outcome'] == 'succeeded'


def test_goal_finishes_in_cancel_request_race(tmp_path):
    flow, ledger, req, _ = setup_flow(tmp_path)
    def finish_first(*identity):
        assert ledger.terminal(*identity, 4)
        return False
    ledger.request_cancel = finish_first
    cancel = threading.Event()
    assert flow.confirmed(cancel)['action'] == 'navigation_already_terminal'
    assert flow.capture(req,cancel)['outcome'] == 'succeeded'


def test_unconfirmed_session_cannot_even_emit_cancel_intent(tmp_path):
    session = TwoFrameEvidenceSession('task','map','bottle',START,EvidenceBuffer(),
                                      sensor_session_id='camera',runtime_generation='generation')
    ledger=NavigationGoalLedger(); ledger.begin('task','nav','uuid')
    ledger.submission_result('task','nav','uuid',True)
    flow=EvidenceAfterNavigation(ledger,session,'obs',invocation_id='nav',goal_id='uuid',
                                 is_current=lambda _:True,is_stopped=lambda _:True,
                                 writer=VerifiedEvidenceWriter(tmp_path))
    with pytest.raises(RuntimeError,match='two-frame'): flow.confirmed(threading.Event())
    assert ledger.snapshot()['cancel_requested'] is False
    flow.close()


@pytest.mark.parametrize('wrong', [('other','nav','uuid'), ('task','other','uuid'), ('task','nav','other')])
def test_wrong_goal_terminal_cannot_authorize_capture(tmp_path, wrong):
    flow, ledger, req, _ = setup_flow(tmp_path)
    cancel = threading.Event(); flow.confirmed(cancel)
    assert not ledger.terminal(*wrong, 5)
    with pytest.raises(RuntimeError, match='terminal'):
        flow.capture(req, cancel)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('kind', ['stop','context','cancel'])
def test_stop_identity_and_cancellation_are_independent_of_terminal(tmp_path, kind):
    flow, ledger, req, _ = setup_flow(tmp_path, is_stopped=lambda _: kind != 'stop',
                                     is_current=lambda _: kind != 'context')
    cancel = threading.Event(); flow.confirmed(cancel)
    assert ledger.terminal('task','nav','uuid',5)
    if kind == 'cancel':
        cancel.set()
        with pytest.raises(RuntimeError, match='cancelled'): flow.capture(req,cancel)
    else:
        assert flow.capture(req,cancel)['code'] == 'CONTEXT_OR_STOP_UNCONFIRMED'
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('corruption',['digest','identity','symlink','oversized'])
def test_file_corruption_never_returns_verified_receipt(tmp_path, corruption):
    def corrupt(root, confirmation, frame):
        saved = save_evidence(root, confirmation, frame)
        directory = Path(saved['saved']); path = directory/'metadata.json'
        meta = json.loads(path.read_text())
        if corruption == 'digest':
            (directory/'color.jpg').write_bytes(b'not the image')
        elif corruption == 'identity':
            meta['task_id'] = 'other'; path.write_text(json.dumps(meta))
        elif corruption == 'symlink':
            (directory/'color.jpg').unlink(); (directory/'color.jpg').symlink_to(directory/'detected.jpg')
        else:
            path.write_bytes(b'x' * (256 * 1024 + 1))
        return saved
    flow, ledger, req, _ = setup_flow(tmp_path, save=corrupt)
    cancel = threading.Event(); flow.confirmed(cancel); ledger.terminal('task','nav','uuid',5)
    with pytest.raises(ValueError): flow.capture(req,cancel)


def test_cancellation_during_save_leaves_only_unreported_artifact(tmp_path):
    entered, release, cancel = threading.Event(), threading.Event(), threading.Event()
    def slow(root, confirmation, frame):
        saved = save_evidence(root, confirmation, frame)
        entered.set(); assert release.wait(2)
        return saved
    flow, ledger, req, _ = setup_flow(tmp_path, save=slow)
    flow.confirmed(cancel); ledger.terminal('task','nav','uuid',5)
    results = []
    thread = threading.Thread(target=lambda: results.append(flow.capture(req,cancel)))
    thread.start(); assert entered.wait(2); cancel.set(); release.set(); thread.join(2)
    assert not thread.is_alive() and results[0]['outcome'] == 'interrupted'
    assert results[0]['code'] == 'WRITE_OUTCOME_DISCARDED'
    assert 'artifact_id' not in results[0]['evidence']
    assert len(list(tmp_path.iterdir())) == 1  # Orphan, never presented as task success.
