import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_manager import Manager, Conflict, PreparationPending


def test_cancel_during_preflight_never_launches(tmp_path):
    entered, unblock = threading.Event(), threading.Event()
    spawned, errors = [], []
    def probe(_):
        entered.set()
        assert unblock.wait(3)
        return {'ready': True}
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **kw: spawned.append(a), preflight=probe)
    def submit():
        try:
            manager.start({'task': 'find_bottle', 'allow_motion': True, 'request_id': 'request-123'})
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=submit)
    thread.start()
    assert entered.wait(3)
    with pytest.raises(Conflict):
        manager.start({'task': 'find_bottle', 'allow_motion': True, 'request_id': 'request-456'})
    assert manager.cancel_preparation('request-other') is False
    assert manager.cancel_preparation('request-123') is True
    unblock.set()
    thread.join(3)
    assert not thread.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], Conflict)
    assert spawned == [] and manager.motion_ownership.inspect()['state'] == 'free'


def test_cancel_after_durable_intent_before_spawn_is_never_lost(tmp_path):
    """The independent cancellation path remains effective during disk I/O."""
    intent_saved, unblock = threading.Event(), threading.Event()
    spawned, errors = [], []
    manager = Manager(tmp_path/'state', tmp_path/'photos', tmp_path/'launcher',
                      spawn=lambda *a, **kw: spawned.append(a),
                      preflight=lambda _: {'ready': True})
    real_save = manager._save
    def slow_intent_save():
        real_save()
        if (manager.current or {}).get('launch_state') == 'intent_saved_before_spawn':
            intent_saved.set()
            assert unblock.wait(3)
    manager._save = slow_intent_save
    def submit():
        try:
            manager.start({'task': 'find_bottle', 'allow_motion': True, 'request_id': 'race-intent-1'})
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=submit)
    thread.start()
    try:
        assert intent_saved.wait(3)
        assert manager.cancel_preparation('race-intent-1') is True
    finally:
        unblock.set()
        thread.join(3)
    assert not thread.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], Conflict)
    assert spawned == []
    assert manager.motion_ownership.inspect()['state'] == 'free'
    assert manager.current['state'] == 'interrupted'
    assert manager.current['interruption_reason'] == 'preparation_cancelled'
    receipt = manager.request_status('race-intent-1')
    assert receipt['accepted'] and receipt['task_id'] == manager.current['id']
    # A retry with the same request is resolved to the durable interrupted task,
    # not turned into a second motion attempt.
    assert manager.start({'task': 'find_bottle', 'allow_motion': True,
                          'request_id': 'race-intent-1'})['duplicate'] is True
    assert spawned == []


def test_crash_before_intent_retains_unknown_request_and_lease(tmp_path):
    """A leftover lease cannot be interpreted as a definite rejected request."""
    root, photos = tmp_path/'state', tmp_path/'photos'
    first = Manager(root, photos, tmp_path/'launcher')
    first.motion_ownership.acquire('orphaned-task', 'find_bottle')
    first.motion_ownership.close_without_release()  # simulate a dead owner process
    second = Manager(root, photos, tmp_path/'launcher',
                     spawn=lambda *a, **kw: pytest.fail('orphan must not auto-replay'))
    assert second.motion_ownership.inspect()['state'] == 'reserved'
    with pytest.raises(PreparationPending):
        second.request_status('unknown-request')
    with pytest.raises(Conflict):
        second.start({'task': 'find_bottle', 'allow_motion': True, 'request_id': 'unknown-request'})


def test_cancel_runtime_preparation_stops_subsequent_components(tmp_path):
    from runtime.manager import Runtime
    entered, unblock = threading.Event(), threading.Event()
    calls, errors = [], []
    class Process:
        pid = 999999
        def poll(self): return None
    def probe(_):
        entered.set()
        assert unblock.wait(3)
        return {'ready': True}
    def spawn(command, **_):
        calls.append(command[-1])
        return Process()
    runtime = Runtime(tmp_path, 'entry', probe, spawn=spawn, scan=lambda: [])
    def switch():
        try: runtime.switch('search')
        except Exception as exc: errors.append(exc)
    thread = threading.Thread(target=switch)
    thread.start()
    assert entered.wait(3)
    assert runtime.cancel_startup() is True
    unblock.set()
    thread.join(3)
    assert not thread.is_alive() and errors
    assert calls == ['stack'] and runtime.mode == 'standby'
    assert runtime.status()['state'] == 'degraded'
    for row in runtime.children.values(): row['log'].close()


def test_cancel_before_runtime_switch_is_not_lost(tmp_path):
    from runtime.manager import Runtime
    cancelled = threading.Event()
    cancelled.set()
    runtime = Runtime(tmp_path, 'entry', lambda _: {'ready': True},
                      spawn=lambda *a, **kw: pytest.fail('cancelled request spawned a process'),
                      scan=lambda: [])
    with pytest.raises(RuntimeError, match='取消'):
        runtime.switch('search', cancel_event=cancelled)
    assert runtime.children == {} and runtime.mode == 'standby'


def test_start_deadline_expiring_during_preflight_prevents_spawn(tmp_path):
    spawned=[]
    def preflight(_):
        time.sleep(.06)
        return {'ready':True}
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry',
                    spawn=lambda *a,**kw:spawned.append(a),preflight=preflight)
    with pytest.raises(Conflict,match='期限'):
        manager.start({'task':'find_bottle','allow_motion':True,'request_id':'request-123',
                       'start_deadline_monotonic_s':time.monotonic()+.02})
    assert spawned==[] and manager.motion_ownership.inspect()['state']=='free'


def test_invalid_search_adapter_rejected_before_preflight_or_motion(tmp_path,monkeypatch):
    monkeypatch.setenv('ROSDEMO_SEARCH_SKILLS_ADAPTER','bad-value')
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry',
                    spawn=lambda *a,**kw:pytest.fail('spawned'),
                    preflight=lambda _:pytest.fail('preflight must not run'))
    with pytest.raises(ValueError,match='ROSDEMO_SEARCH_SKILLS_ADAPTER'):
        manager.start({'task':'find_bottle','allow_motion':True,'request_id':'request-123'})
    assert manager.motion_ownership.inspect()['state']=='free'


def test_cleanup_failure_retains_owner_even_with_zero_wheel_feedback(tmp_path):
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry')
    manager.motion_ownership.acquire('task-a','find_bottle')
    manager.motion_ownership.update('active',12345)
    manager._group_gone=lambda _:True
    manager._legacy_motion_locks_free=lambda **_:True
    manager.current={'id':'task-a','task':'find_bottle','state':'finished',
                     'result':{'stopped_verified':True,'cleanup_errors':[{'step':'cancel_navigation','error':'timeout'}]}}
    manager._release_owner_if_safe()
    assert manager.motion_ownership.inspect()['state']=='reserved'
    manager.current['result']['cleanup_errors']='invalid'
    manager._release_owner_if_safe()
    assert manager.motion_ownership.inspect()['state']=='reserved'
    manager.current['result']['cleanup_errors']=[]
    manager._release_owner_if_safe()
    assert manager.motion_ownership.inspect()['state']=='free'


def test_cleanup_failure_needs_explicit_handoff_inspection(tmp_path):
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry')
    manager.motion_ownership.acquire('task-a','find_bottle')
    manager.motion_ownership.update('active',12345)
    manager._group_gone=lambda _:True
    manager._legacy_motion_locks_free=lambda **_:True
    manager._task_legacy_lockpath=lambda:tmp_path/'legacy.lock'
    manager.current={'id':'task-a','task':'find_bottle','state':'finished',
                     'result':{'stopped_verified':True,'cleanup_errors':[{'step':'cancel_navigation'}]}}
    with pytest.raises(Conflict,match='清理未确认'):
        manager.acknowledge_stop('task-a',True)
    assert manager.motion_ownership.inspect()['state']=='reserved'
    manager.acknowledge_stop('task-a',True,handoff_inspected=True)
    assert manager.motion_ownership.inspect()['state']=='free'
    assert manager.current['operator_stop_ack'] is True
