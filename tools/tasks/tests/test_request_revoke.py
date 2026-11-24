"""Request revocation uses fake executors and temporary storage only."""
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_manager as tm


def payload(key='late-request-1'):
    return {'task':'find_bottle', 'allow_motion':True, 'request_id':key}


def manager(tmp_path, spawn=None, preflight=None):
    return tm.Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry',
                      spawn=spawn or (lambda *a, **k: pytest.fail('unexpected spawn')),
                      preflight=preflight)


def test_delayed_request_is_rejected_after_revoke_and_restart(tmp_path):
    m=manager(tmp_path)
    result=m.revoke_unaccepted_request('late-request-1')
    assert result == {'request_id':'late-request-1','revoked':True,'accepted':False,'task_id':None,'stopped_verified':None}
    assert m.request_status('late-request-1')['revoked'] is True
    with pytest.raises(tm.Conflict,match='永久撤销'):m.start(payload())
    restored=manager(tmp_path)
    with pytest.raises(tm.Conflict,match='永久撤销'):restored.start(payload())
    assert restored.revoke_unaccepted_request('late-request-1')['revoked'] is True


def test_preflight_request_cancelled_before_revoke_ack(tmp_path):
    entered,unblock=threading.Event(),threading.Event();errors=[]
    def probe(_):
        entered.set();assert unblock.wait(3);return {'ready':True}
    m=manager(tmp_path,preflight=probe)
    def start():
        try:m.start(payload())
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=start);thread.start()
    try:
        assert entered.wait(3)
        assert m.revoke_unaccepted_request('late-request-1')['revoked']
    finally:
        unblock.set();thread.join(3)
    assert not thread.is_alive() and len(errors)==1 and isinstance(errors[0],tm.Conflict)
    assert m.motion_ownership.inspect()['state']=='free'
    with pytest.raises(tm.Conflict):m.start(payload())


def test_persisted_revocation_is_rechecked_after_preflight(tmp_path):
    entered,unblock=threading.Event(),threading.Event();errors=[]
    def probe(_):
        entered.set();assert unblock.wait(3);return {'ready':True}
    m=manager(tmp_path,preflight=probe)
    def start():
        try:m.start(payload())
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=start);thread.start()
    try:
        assert entered.wait(3)
        assert m.revoke_unaccepted_request('late-request-1')['revoked']
        # Simulate a lost token signal: persisted denial is an independent guard.
        with m.preparation_guard:m.preparation_cancel.clear()
    finally:
        unblock.set();thread.join(3)
    assert not thread.is_alive() and len(errors)==1
    assert isinstance(errors[0],tm.Conflict) and '永久撤销' in str(errors[0])
    assert m.motion_ownership.inspect()['state']=='free'


def test_registered_request_waiting_for_manager_lock(tmp_path):
    m=manager(tmp_path);errors=[]
    def start():
        try:m.start(payload())
        except Exception as exc:errors.append(exc)
    # The re-entrant lock lets this thread revoke while start has registered
    # its token and is waiting for the manager lock.
    with m.lock:
        thread=threading.Thread(target=start);thread.start()
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            with m.preparation_guard:
                if m.preparation_request_id=='late-request-1':break
            time.sleep(.005)
        else:pytest.fail('request did not register')
        assert m.revoke_unaccepted_request('late-request-1')['revoked']
    thread.join(3)
    assert not thread.is_alive() and len(errors)==1 and isinstance(errors[0],tm.Conflict)
    assert m.current is None


def test_already_accepted_never_claimed_revoked_or_stopped(tmp_path):
    proc=SimpleNamespace(poll=lambda:None)
    m=manager(tmp_path,spawn=lambda *a, **k:proc)
    try:
        started=m.start(payload())
        result=m.revoke_unaccepted_request('late-request-1')
        assert result['accepted'] is True and result['revoked'] is False
        assert result['task_id']==started['id'] and result['stopped_verified'] is None
        assert m.request_status('late-request-1')['accepted']
    finally:
        if m.log:m.log.close()
        m.motion_ownership.close_without_release()


def test_persist_failure_enters_maintenance_without_success(tmp_path,monkeypatch):
    m=manager(tmp_path)
    def fail(*_):raise OSError('disk failure')
    monkeypatch.setattr(tm,'write_json',fail)
    with pytest.raises(OSError):m.revoke_unaccepted_request('late-request-1')
    assert m.recovery_error['code']=='TASK_STATE_WRITE_UNCERTAIN'
    with pytest.raises(tm.Conflict):m.start(payload())
    with pytest.raises(tm.Conflict):m.revoke_unaccepted_request('other-request-1')


def test_invalid_or_full_revocation_is_fail_closed(tmp_path,monkeypatch):
    m=manager(tmp_path)
    with pytest.raises(ValueError):m.revoke_unaccepted_request('short')
    with pytest.raises(ValueError):m.revoke_unaccepted_request('x'*101)
    monkeypatch.setattr(tm,'MAX_REVOKED_REQUESTS',1)
    assert m.revoke_unaccepted_request('first-id-1')['revoked']
    with pytest.raises(tm.Conflict,match='已满'):m.revoke_unaccepted_request('second-id-2')
    assert m.revoke_unaccepted_request('first-id-1')['revoked']


@pytest.mark.parametrize('revoked',[['short'],['duplicate','duplicate'],{'invalid':True},['x'*101]])
def test_corrupt_revocations_preserve_file_and_enter_maintenance(tmp_path,revoked):
    state=tmp_path/'state';state.mkdir()
    path=state/'manager.json';raw=json.dumps({'current':None,'revoked_requests':revoked})
    path.write_text(raw)
    m=manager(tmp_path)
    assert m.recovery_error['code']=='TASK_STATE_UNREADABLE' and path.read_text()==raw
    with pytest.raises(tm.Conflict):m.revoke_unaccepted_request('request-123')


def test_orphaned_ownership_does_not_claim_revoke(tmp_path):
    m=manager(tmp_path)
    m.motion_ownership.acquire('orphan-task','find_bottle')
    m.motion_ownership.close_without_release()
    restored=manager(tmp_path)
    with pytest.raises(tm.PreparationPending):restored.revoke_unaccepted_request('unknown-request')
    # A newer token merely waiting for the manager lock does not explain an
    # older orphaned lease; it cannot be used to prove this ID unaccepted.
    with restored.preparation_guard:
        restored.preparation_cancel=threading.Event()
        restored.preparation_request_id='unknown-request'
    with pytest.raises(tm.PreparationPending):restored.revoke_unaccepted_request('unknown-request')


def test_owner_bound_registered_request_not_revoked_by_web(tmp_path):
    m=manager(tmp_path)
    with m.preparation_guard:
        m.preparation_request_id='late-request-1'
        m.preparation_owner_digest='a'*64
        m.preparation_cancel=threading.Event()
    with pytest.raises(tm.Conflict,match='独立归属'):m.revoke_unaccepted_request('late-request-1')
    assert not m.preparation_cancel.is_set()


def test_slow_revoke_write_does_not_block_preparation_cancel(tmp_path):
    m=manager(tmp_path);entered=threading.Event();unblock=threading.Event();errors=[]
    real_save=m._save
    def slow_save():
        entered.set();assert unblock.wait(3);real_save()
    m._save=slow_save
    def revoke():
        try:m.revoke_unaccepted_request('old-request')
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=revoke);thread.start()
    try:
        assert entered.wait(3)
        with m.preparation_guard:
            m.preparation_request_id='other-request';m.preparation_owner_digest=None
            m.preparation_cancel=threading.Event()
        assert m.cancel_preparation('other-request')
        assert m.preparation_cancel.is_set()
    finally:
        unblock.set();thread.join(3)
    assert not thread.is_alive() and not errors


def test_revoke_during_blocked_spawn_signals_before_manager_lock(tmp_path):
    spawned,unblock=threading.Event(),threading.Event();signals=[];errors=[]
    proc=SimpleNamespace(send_signal=lambda sig:signals.append(sig),poll=lambda:None)
    def spawn(*_,**__):
        # Like a real blocked Popen, the process object is not yet returned.
        spawned.set();assert unblock.wait(3);return proc
    m=manager(tmp_path,spawn=spawn)
    def start():
        try:m.start(payload())
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=start);thread.start()
    try:
        assert spawned.wait(3)
        # HTTP performs this operation before attempting the manager lock.
        m.signal_unbound_preparation('late-request-1')
        assert m.preparation_cancel.is_set()
    finally:
        unblock.set();thread.join(3)
    try:
        assert not thread.is_alive()
        result=m.revoke_unaccepted_request('late-request-1')
        assert result['accepted'] is True and result['revoked'] is False
        assert signals and result['stopped_verified'] is None
    finally:
        if m.log:m.log.close()
        m.motion_ownership.close_without_release()


def test_cancel_still_signals_when_poll_persistence_fails(tmp_path):
    signals=[];proc=SimpleNamespace(poll=lambda:None,send_signal=lambda sig:signals.append(sig))
    m=manager(tmp_path,spawn=lambda *a,**k:proc)
    try:
        task_id=m.start(payload())['id']
        def fail():raise OSError('disk I/O failure')
        m.poll=fail
        result=m.cancel(task_id)
        assert signals and result['stopped_verified'] is None
        assert result['record_persisted'] is False and result['cancel_requested'] is True
        assert m.recovery_error['code']=='TASK_STATE_WRITE_UNCERTAIN'
    finally:
        if m.log:m.log.close()
        m.motion_ownership.close_without_release()


def test_post_replace_failure_remains_fail_closed_in_memory(tmp_path,monkeypatch):
    m=manager(tmp_path);original=tm.write_json
    def fail_after_replace(path,value):
        original(path,value)
        raise OSError('directory sync failure after replacement')
    monkeypatch.setattr(tm,'write_json',fail_after_replace)
    with pytest.raises(OSError):m.revoke_unaccepted_request('late-request-1')
    assert m.recovery_error and m.revoked_requests=={'late-request-1'}
    with pytest.raises(tm.Conflict):m.start(payload())
    # Once storage is available, a restart sees the saved tombstone.
    monkeypatch.setattr(tm,'write_json',original)
    restored=manager(tmp_path)
    with pytest.raises(tm.Conflict,match='永久撤销'):restored.start(payload())
