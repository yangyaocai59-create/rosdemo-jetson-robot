"""Isolated temp DB and inert child tests. No ROS or physical devices."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
from framework.request_tombstone_candidate import AuthenticatedCaller, TombstoneJournal

CALLER = AuthenticatedCaller('session-alice')
OTHER = AuthenticatedCaller('session-bob')
REQUEST = 'request-123456789'


def test_unknown_revocation_survives_reopen_and_blocks_late_post(tmp_path):
    path = tmp_path / 'journal.sqlite'
    journal = TombstoneJournal.create(path)
    assert journal.revoke(CALLER, REQUEST) == {'phase': 'unseen', 'cancel_required': False, 'stop_confirmed': False}
    assert TombstoneJournal(path).claim(CALLER, REQUEST) == 'revoked'
    assert journal.claim(OTHER, REQUEST) == 'admitted'
    assert journal.claim(CALLER, 'another-request') == 'admitted'
    assert path.stat().st_mode & 0o077 == 0


def test_claim_then_revoke_requires_cancellation_not_claimed_stop(tmp_path):
    journal = TombstoneJournal.create(tmp_path / 'journal')
    assert journal.claim(CALLER, REQUEST) == 'admitted'
    assert journal.claim(CALLER, REQUEST) == 'duplicate'
    assert journal.revoke(CALLER, REQUEST) == {'phase': 'preparing', 'cancel_required': True, 'stop_confirmed': False}
    assert journal.mark_running(CALLER, REQUEST) is False
    assert journal.claim(CALLER, REQUEST) == 'revoked'


def test_revocation_of_running_is_not_stop_confirmation(tmp_path):
    journal = TombstoneJournal.create(tmp_path / 'journal')
    assert journal.claim(CALLER, REQUEST) == 'admitted'
    assert journal.mark_running(CALLER, REQUEST) is True
    assert journal.revoke(CALLER, REQUEST) == {'phase': 'running', 'cancel_required': True, 'stop_confirmed': False}
    journal.mark_finished(CALLER, REQUEST)
    assert journal.revoke(CALLER, REQUEST) == {'phase': 'finished', 'cancel_required': False, 'stop_confirmed': False}
    assert journal.claim(CALLER, REQUEST) == 'revoked'


def test_race_admission_revocation_has_exactly_one_order(tmp_path):
    journal = TombstoneJournal.create(tmp_path / 'journal')
    for number in range(30):
        request = f'request-{number:08d}'
        barrier = threading.Barrier(2)
        def claim():
            barrier.wait()
            return journal.claim(CALLER, request)
        def revoke():
            barrier.wait()
            return journal.revoke(CALLER, request)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(claim), pool.submit(revoke)
            admitted, revocation = a.result(), b.result()
        assert (admitted, revocation['phase'], revocation['cancel_required']) in (
            ('revoked', 'unseen', False), ('admitted', 'preparing', True))
        assert revocation['stop_confirmed'] is False
        assert journal.claim(CALLER, request) == 'revoked'


def test_concurrent_duplicate_claim_has_one_admission(tmp_path):
    journal = TombstoneJournal.create(tmp_path / 'journal')
    barrier = threading.Barrier(8)
    def claim():
        barrier.wait()
        return journal.claim(CALLER, REQUEST)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: claim(), range(8)))
    assert results.count('admitted') == 1
    assert results.count('duplicate') == 7


def test_claim_and_revoke_serialize_across_processes(tmp_path):
    path = tmp_path / 'journal'
    TombstoneJournal.create(path)
    gate = tmp_path / 'go'
    code = """import json,pathlib,sys,time
sys.path.insert(0,sys.argv[1])
from framework.request_tombstone_candidate import AuthenticatedCaller,TombstoneJournal
j=TombstoneJournal(sys.argv[2])
pathlib.Path(sys.argv[4]).touch()
while not pathlib.Path(sys.argv[3]).exists(): time.sleep(.002)
c=AuthenticatedCaller('session-alice')
result=(j.claim(c,'request-123456789') if sys.argv[5]=='claim' else j.revoke(c,'request-123456789'))
print(json.dumps(result),flush=True)
"""
    import json
    children = [subprocess.Popen([sys.executable, '-c', code, str(TOOLS), str(path), str(gate),
                                  str(tmp_path / (action + '.ready')), action],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for action in ('claim', 'revoke')]
    try:
        end = time.monotonic() + 10
        while time.monotonic() < end and not all((tmp_path / (x + '.ready')).exists() for x in ('claim','revoke')):
            time.sleep(.005)
        assert all((tmp_path / (x + '.ready')).exists() for x in ('claim','revoke'))
        gate.touch()
        outputs = [p.communicate(timeout=10) for p in children]
        assert all(p.returncode == 0 for p in children), outputs
        admission, revocation = [json.loads(stdout) for stdout, _ in outputs]
        assert (admission, revocation['phase'], revocation['cancel_required']) in (
            ('revoked', 'unseen', False), ('admitted', 'preparing', True))
        assert TombstoneJournal(path).claim(CALLER, REQUEST) == 'revoked'
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def test_child_crash_uncommitted_transaction_rolls_back_not_fake_success(tmp_path):
    path = tmp_path / 'journal'
    journal = TombstoneJournal.create(path)
    # Only inert SQLite writes; emulate process death before commit.
    code = """import hashlib,sqlite3,sys,os
p=hashlib.sha256(b'principal\\0session-alice').digest()
r=hashlib.sha256(b'request\\0request-123456789').digest()
c=sqlite3.connect(sys.argv[1],isolation_level=None)
c.execute('BEGIN IMMEDIATE')
c.execute(\"INSERT INTO requests VALUES(?,?,'unseen',1)\",(p,r))
os._exit(41)
"""
    child = subprocess.run([sys.executable, '-c', code, str(path)], timeout=10)
    assert child.returncode == 41
    assert TombstoneJournal(path).claim(CALLER, REQUEST) == 'admitted'
    assert journal.revoke(CALLER, REQUEST)['cancel_required'] is True


def test_child_crash_after_commit_preserves_tombstone(tmp_path):
    path = tmp_path / 'journal'
    TombstoneJournal.create(path)
    code = """import os,sys
sys.path.insert(0,sys.argv[1])
from framework.request_tombstone_candidate import AuthenticatedCaller,TombstoneJournal
TombstoneJournal(sys.argv[2]).revoke(AuthenticatedCaller('session-alice'),'request-123456789')
os._exit(42)
"""
    child = subprocess.run([sys.executable, '-c', code, str(TOOLS), str(path)], timeout=10)
    assert child.returncode == 42
    assert TombstoneJournal(path).claim(CALLER, REQUEST) == 'revoked'


def test_delayed_post_child_cannot_create_marker_after_revocation(tmp_path):
    path = tmp_path / 'journal'
    marker = tmp_path / 'inert-child-marker'
    TombstoneJournal.create(path).revoke(CALLER, REQUEST)
    code = """import pathlib,sys
sys.path.insert(0,sys.argv[1])
from framework.request_tombstone_candidate import AuthenticatedCaller,TombstoneJournal
if TombstoneJournal(sys.argv[2]).claim(AuthenticatedCaller('session-alice'),'request-123456789')=='admitted':
    pathlib.Path(sys.argv[3]).write_text('would launch inert work')
"""
    child = subprocess.run([sys.executable, '-c', code, str(TOOLS), str(path), str(marker)], timeout=10)
    assert child.returncode == 0
    assert not marker.exists()


def test_missing_uninitialized_or_corrupt_journal_fails_closed(tmp_path):
    path = tmp_path / 'journal'
    with pytest.raises(sqlite3.Error):
        TombstoneJournal(path)
    path.touch()
    with pytest.raises(RuntimeError):
        TombstoneJournal(path)
    with pytest.raises(FileExistsError):
        TombstoneJournal.create(path)
    path.write_bytes(b'not a sqlite database')
    with pytest.raises(sqlite3.Error):
        TombstoneJournal(path)


def test_replaced_or_removed_after_open_does_not_recreate(tmp_path):
    path = tmp_path / 'journal'
    journal = TombstoneJournal.create(path)
    journal.revoke(CALLER, REQUEST)
    path.unlink()
    with pytest.raises(sqlite3.Error):
        journal.claim(CALLER, REQUEST)
    assert not path.exists()
    path.touch()
    with pytest.raises(RuntimeError):
        journal.claim(CALLER, REQUEST)


@pytest.mark.parametrize('caller,request_id', [(None,REQUEST), ('session-alice',REQUEST),
    (AuthenticatedCaller(''),REQUEST), (AuthenticatedCaller('session-alice'),'bad'),
    (AuthenticatedCaller('session-alice'),None)])
def test_bad_identity_and_request_are_not_silently_accepted(tmp_path, caller, request_id):
    journal = TombstoneJournal.create(tmp_path / 'journal')
    with pytest.raises(ValueError):
        journal.revoke(caller, request_id)
    assert journal.claim(CALLER, REQUEST) == 'admitted'


def test_commit_errors_are_not_converted_to_success(tmp_path, monkeypatch):
    journal = TombstoneJournal.create(tmp_path / 'journal')
    def fail_connect():
        raise sqlite3.OperationalError('simulated storage error')
    monkeypatch.setattr(journal, '_connect', fail_connect)
    with pytest.raises(sqlite3.OperationalError):
        journal.revoke(CALLER, REQUEST)
