"""Recovery checks use fake processes and temporary files only."""
import json
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_manager import Conflict, Manager
from framework.motion_ownership import MotionOwnership
import task_manager


class FakeProcess:
    pid = 900001

    def poll(self):
        return None

    def send_signal(self, _):
        raise AssertionError('inspection must not signal a task')


def make_running(tmp_path):
    root = tmp_path / 'state'
    manager = Manager(root, tmp_path / 'photos', tmp_path / 'entry',
                      spawn=lambda *a, **kw: FakeProcess())
    manager.start({'task': 'find_bottle', 'allow_motion': True,
                   'request_id': 'recovery-test-1'})
    return root, manager


def test_live_owner_is_not_overwritten_or_signalled(tmp_path):
    root, first = make_running(tmp_path)
    try:
        state = (root / 'manager.json').read_bytes()
        events = (root / 'events.jsonl').read_bytes()
        second = Manager(root, tmp_path / 'photos', tmp_path / 'entry',
                         spawn=lambda *a, **kw: pytest.fail('must not spawn'))
        assert second.recovery_error['code'] == 'TASK_OWNER_UNVERIFIED'
        assert second.status()['current']['interruption_reason'] == 'owner_unverified'
        assert (root / 'manager.json').read_bytes() == state
        assert (root / 'events.jsonl').read_bytes() == events
        with pytest.raises(Conflict):
            second.start({'task': 'find_bottle', 'allow_motion': True,
                          'request_id': 'recovery-test-2'})
        assert first.motion_ownership.handle is not None
    finally:
        first.log.close()
        first.motion_ownership.close_without_release()


def test_dead_manager_recovery_keeps_record_and_marks_interrupted(tmp_path):
    root, first = make_running(tmp_path)
    first.log.close()
    first.motion_ownership.close_without_release()
    second = Manager(root, tmp_path / 'photos', tmp_path / 'entry',
                     spawn=lambda *a, **kw: pytest.fail('must not spawn'))
    assert second.recovery_error is None
    assert second.current['state'] == 'interrupted'
    assert second.current['interruption_reason'] == 'service_restart'
    assert second.motion_ownership.inspect()['state'] == 'reserved'
    assert json.loads((root / 'manager.json').read_text())['current']['state'] == 'interrupted'


def test_simultaneous_recoveries_do_not_both_write(tmp_path, monkeypatch):
    root, first = make_running(tmp_path)
    first.log.close()
    first.motion_ownership.close_without_release()
    before = (root / 'manager.json').read_bytes()
    events_before = (root / 'events.jsonl').read_bytes()
    entering, proceed = threading.Event(), threading.Event()
    original = Manager._event

    def pause_recovery(self, code, message):
        if code == 'service_interrupted':
            entering.set()
            assert proceed.wait(3)
        return original(self, code, message)

    monkeypatch.setattr(Manager, '_event', pause_recovery)
    outcomes = []
    thread = threading.Thread(target=lambda: outcomes.append(
        Manager(root, tmp_path / 'photos', tmp_path / 'entry')))
    thread.start()
    try:
        assert entering.wait(3)
        concurrent = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
        assert concurrent.recovery_error['code'] == 'TASK_RECOVERY_WRITE_UNCERTAIN'
        assert (root / 'manager.json').read_bytes() == before
        assert (root / 'events.jsonl').read_bytes() == events_before
    finally:
        proceed.set(); thread.join(3)
    assert not thread.is_alive()
    assert len(outcomes) == 1 and outcomes[0].recovery_error is None
    assert outcomes[0].current['state'] == 'interrupted'


def test_stale_snapshot_after_serial_recovery_is_not_written(tmp_path, monkeypatch):
    root, first = make_running(tmp_path)
    first.log.close(); first.motion_ownership.close_without_release()
    second_loaded, first_done = threading.Event(), threading.Event()
    original_guard = MotionOwnership.recovery_guard

    @contextmanager
    def order_guards(owner, task_id):
        if threading.current_thread().name == 'second-recovery':
            # Constructor has loaded its snapshot but has not acquired guard.
            second_loaded.set(); assert first_done.wait(3)
            with original_guard(owner, task_id): yield
        else:
            assert second_loaded.wait(3)
            with original_guard(owner, task_id): yield
            first_done.set()

    monkeypatch.setattr(MotionOwnership, 'recovery_guard', order_guards)
    outcomes, errors = {}, []
    def load(name):
        try:outcomes[name] = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
        except Exception as exc:errors.append(exc)
    t1 = threading.Thread(target=load, args=('first',), name='first-recovery')
    t2 = threading.Thread(target=load, args=('second',), name='second-recovery')
    t1.start(); t2.start(); t1.join(4); t2.join(4)
    assert not t1.is_alive() and not t2.is_alive() and not errors
    assert outcomes['first'].recovery_error is None
    assert outcomes['second'].recovery_error['code'] == 'TASK_OWNER_UNVERIFIED'
    assert json.loads((root / 'manager.json').read_text())['current']['interruption_reason'] == 'service_restart'
    rows = [json.loads(line) for line in (root / 'events.jsonl').read_text().splitlines()]
    assert sum(row['code'] == 'service_interrupted' for row in rows) == 1


def test_marker_appearing_between_initial_check_and_guard_stops_recovery(tmp_path, monkeypatch):
    root, first = make_running(tmp_path)
    first.log.close(); first.motion_ownership.close_without_release()
    before = (root / 'manager.json').read_bytes()
    events_before = (root / 'events.jsonl').read_bytes()
    task_id = first.current['id']
    original_guard = MotionOwnership.recovery_guard

    @contextmanager
    def add_marker_then_lock(owner, task_id):
        # The constructor has passed its first lstat but has not acquired the
        # motion lock. Model a former owner's failed terminal commit here.
        (root / 'terminal_write_pending.json').write_text(json.dumps({'task_id':task_id}))
        with original_guard(owner, task_id): yield

    monkeypatch.setattr(MotionOwnership, 'recovery_guard', add_marker_then_lock)
    second = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
    assert second.recovery_error['code'] == 'TASK_TERMINAL_WRITE_UNCERTAIN'
    assert second.uncertain_terminal_task_id == task_id
    assert (root / 'manager.json').read_bytes() == before
    assert (root / 'events.jsonl').read_bytes() == events_before
    assert (root / 'terminal_write_pending.json').is_file()


@pytest.mark.parametrize('damage', ['missing_lock', 'missing_record', 'mismatched_record', 'symlink_lock'])
def test_unverifiable_recovery_never_writes(tmp_path, damage):
    root, first = make_running(tmp_path)
    first.log.close()
    first.motion_ownership.close_without_release()
    if damage == 'missing_lock':
        (root / 'motion_owner.lock').unlink()
    elif damage == 'missing_record':
        (root / 'motion_owner.json').unlink()
    elif damage == 'mismatched_record':
        path = root / 'motion_owner.json'
        row = json.loads(path.read_text()); row['task_id'] = 'someone-else'
        path.write_text(json.dumps(row))
    else:
        (root / 'motion_owner.lock').unlink()
        (root / 'motion_owner.lock').symlink_to(tmp_path / 'elsewhere')
    state = (root / 'manager.json').read_bytes()
    events = (root / 'events.jsonl').read_bytes()
    second = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
    assert second.recovery_error['code'] == 'TASK_OWNER_UNVERIFIED'
    assert (root / 'manager.json').read_bytes() == state
    assert (root / 'events.jsonl').read_bytes() == events


@pytest.mark.parametrize('where', ['event_after_append', 'state_after_replace'])
def test_ambiguous_recovery_write_stays_in_maintenance_across_restart(tmp_path, monkeypatch, where):
    root, first = make_running(tmp_path)
    first.log.close(); first.motion_ownership.close_without_release()
    real_append = task_manager.append_json
    real_write = task_manager.write_json

    def fail_after_append(path, row):
        real_append(path, row)
        raise OSError('simulated ambiguous event durability')

    def fail_after_replace(path, row):
        real_write(path, row)
        if Path(path).name == 'manager.json':
            raise OSError('simulated ambiguous state durability')

    with monkeypatch.context() as m:
        if where == 'event_after_append':m.setattr(task_manager, 'append_json', fail_after_append)
        else:m.setattr(task_manager, 'write_json', fail_after_replace)
        second = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
    assert second.recovery_error['code'] == 'TASK_RECOVERY_WRITE_UNCERTAIN'
    assert second.status()['current']['recovery_record_unconfirmed'] is True
    assert not second.status()['recoverable']
    assert second.motion_ownership.inspect()['state'] == 'reserved'
    marker = root / 'recovery_write_pending.json'
    assert json.loads(marker.read_text())['task_id'] == first.current['id']
    restored = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
    assert restored.recovery_error['code'] == 'TASK_RECOVERY_WRITE_UNCERTAIN'
    assert restored.status()['current']['recovery_record_unconfirmed'] is True
    with pytest.raises(Conflict):
        restored.start({'task':'find_bottle', 'allow_motion':True, 'request_id':'new-request-1'})
    assert restored.motion_ownership.inspect()['state'] == 'reserved'


def test_recovery_marker_appearing_before_guard_blocks_write(tmp_path, monkeypatch):
    root, first = make_running(tmp_path)
    first.log.close(); first.motion_ownership.close_without_release()
    state = (root / 'manager.json').read_bytes()
    events = (root / 'events.jsonl').read_bytes()
    original_guard = MotionOwnership.recovery_guard

    @contextmanager
    def add_marker(owner, task_id):
        (root / 'recovery_write_pending.json').write_text(json.dumps({'task_id':task_id}))
        with original_guard(owner, task_id):yield
    monkeypatch.setattr(MotionOwnership, 'recovery_guard', add_marker)
    second = Manager(root, tmp_path / 'photos', tmp_path / 'entry')
    assert second.recovery_error['code'] == 'TASK_RECOVERY_WRITE_UNCERTAIN'
    assert (root / 'manager.json').read_bytes() == state
    assert (root / 'events.jsonl').read_bytes() == events
    assert second.motion_ownership.inspect()['state'] == 'reserved'


def test_uncertain_recovery_projects_cached_announcements_without_changing_raw_record(tmp_path, monkeypatch):
    from speech_output import SpeechOutput
    root, first = make_running(tmp_path)
    first.log.close(); first.motion_ownership.close_without_release()
    original=task_manager.write_json
    def fail_state(path,row):
        original(path,row)
        if Path(path).name=='manager.json':raise OSError('ambiguous sync')
    with monkeypatch.context() as m:
        m.setattr(task_manager,'write_json',fail_state)
        restored=Manager(root,tmp_path/'photos',tmp_path/'entry')
    raw=restored.events[-1]
    assert raw['code']=='service_interrupted'
    output=SpeechOutput(restored,threading.Lock(),enabled=False)
    output.queue.pending=[raw]
    assert not output.still_current(raw)
    assert output.collect()
    projected=output.queue.pending[0]
    assert projected['code']=='recovery_unconfirmed'
    assert projected['recovery_record_unconfirmed'] is True
    assert output.still_current(projected)
    assert restored.events[-1]['code']=='service_interrupted'
    restarted=Manager(root,tmp_path/'photos',tmp_path/'entry')
    assert restarted.event_list(0)[-1]['code']=='recovery_unconfirmed'


@pytest.mark.parametrize('where',['marker_before_write','marker_after_write','marker_unlink'])
def test_recovery_marker_failures_preserve_owner_and_do_not_escape_constructor(tmp_path,monkeypatch,where):
    root,first=make_running(tmp_path)
    first.log.close();first.motion_ownership.close_without_release()
    original_write=task_manager.write_json
    original_unlink=Path.unlink
    def fail_write(path,row):
        marker=Path(path).name=='recovery_write_pending.json'
        if marker and where=='marker_before_write':raise OSError('before marker')
        original_write(path,row)
        if marker and where=='marker_after_write':raise OSError('after marker')
    def fail_unlink(path,*args,**kwargs):
        if path.name=='recovery_write_pending.json' and where=='marker_unlink':raise OSError('unlink')
        return original_unlink(path,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(task_manager,'write_json',fail_write)
        m.setattr(Path,'unlink',fail_unlink)
        restored=Manager(root,tmp_path/'photos',tmp_path/'entry')
    assert restored.recovery_error['code']=='TASK_RECOVERY_WRITE_UNCERTAIN'
    assert restored.motion_ownership.inspect()['state']=='reserved'
    assert restored.status()['current']['result'] is None
    with pytest.raises(Conflict):restored.start({'task':'find_bottle','allow_motion':True,'request_id':'must-not-start'})
    if where!='marker_before_write':
        assert Manager(root,tmp_path/'photos',tmp_path/'entry').recovery_error['code']=='TASK_RECOVERY_WRITE_UNCERTAIN'
