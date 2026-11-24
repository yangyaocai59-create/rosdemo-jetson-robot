"""Fail-injection uses temporary files and inert child processes only."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
from framework.revocable_lease_lab import LeaseLab, _receive, _send


def until(predicate, timeout=4):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.01)
    pytest.fail('fixture event did not arrive before timeout')


def count(path):
    return len(path.read_text().splitlines()) if path.exists() else 0


def assert_quiet(path):
    before = count(path)
    time.sleep(.45)
    assert count(path) == before


def cleanup_fixture(pid, marker):
    # Never signal an unrelated process if a finished fixture PID was reused.
    try:
        argv = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        if (str(TOOLS / 'framework' / 'revocable_lease_lab.py').encode() in argv
                and str(marker).encode() in argv):
            os.kill(pid, signal.SIGKILL)
    except (FileNotFoundError, ProcessLookupError):
        pass


def test_revoke_after_grant_stops_fake_process_and_rejects_further_work(tmp_path):
    path = tmp_path / 'ticks'
    lab = LeaseLab(path)
    try:
        assert lab.start()['status'] == 'granted'
        until(lambda: count(path) >= 2)
        lab.refresh()
        result = lab.revoke()
        assert result == {'status': 'revoked', 'fake_process_exited': True}
        assert_quiet(path)
    finally:
        lab.close()


def test_lease_expires_without_heartbeats(tmp_path):
    path = tmp_path / 'ticks'
    lab = LeaseLab(path)
    try:
        assert lab.start()['status'] == 'granted'
        until(lambda: count(path) >= 1)
        assert _receive(lab.socket) == {'status': 'lease_expired', 'fake_process_exited': True}
        assert_quiet(path)
    finally:
        lab.close()


def test_wrong_identity_and_replayed_sequence_do_not_keep_lease_alive(tmp_path):
    path = tmp_path / 'ticks'
    lab = LeaseLab(path)
    try:
        assert lab.start()['status'] == 'granted'
        lab.refresh()
        for _ in range(3):
            _send(lab.socket, {'kind': 'refresh', 'identity': 'wrong', 'sequence': 999})
            _send(lab.socket, {'kind': 'refresh', 'identity': lab.identity, 'sequence': 1})
            time.sleep(.06)
        assert _receive(lab.socket) == {'status': 'lease_expired', 'fake_process_exited': True}
        assert_quiet(path)
    finally:
        lab.close()


def test_guard_killed_closes_actor_lease(tmp_path):
    path = tmp_path / 'ticks'
    lab = LeaseLab(path)
    worker = None
    try:
        worker = lab.start()['worker_pid']
        until(lambda: count(path) >= 2)
        lab.process.kill()
        lab.process.wait(timeout=3)
        time.sleep(.5)
        assert_quiet(path)
    finally:
        lab.close()
        if worker:
            cleanup_fixture(worker, path)


def test_queued_heartbeat_cannot_revive_expired_guard(tmp_path):
    path = tmp_path / 'ticks'
    lab = LeaseLab(path)
    try:
        assert lab.start()['status'] == 'granted'
        until(lambda: count(path) >= 2)
        lab.process.send_signal(signal.SIGSTOP)
        until(lambda: Path(f'/proc/{lab.process.pid}/stat').read_text().split(') ')[1].startswith('T'))
        lab.refresh()  # Deliberately queued while the monitor cannot run.
        time.sleep(.45)
        lab.process.send_signal(signal.SIGCONT)
        assert _receive(lab.socket) == {'status': 'lease_expired', 'fake_process_exited': True}
        assert_quiet(path)
    finally:
        if lab.process.poll() is None:
            lab.process.send_signal(signal.SIGCONT)
        lab.close()


def test_controller_sigkill_after_grant_does_not_keep_fake_work_alive(tmp_path):
    path, info = tmp_path / 'ticks', tmp_path / 'info'
    script = '''import json,os,pathlib,sys,time
sys.path.insert(0,sys.argv[1])
from framework.revocable_lease_lab import LeaseLab
lab=LeaseLab(sys.argv[2]);result=lab.start()
temp=pathlib.Path(sys.argv[3]+'.tmp');temp.write_text(json.dumps({'guard':lab.process.pid,'worker':result['worker_pid']}));os.replace(temp,sys.argv[3])
while True:
 lab.refresh();time.sleep(.05)
'''
    owner = subprocess.Popen([sys.executable, '-I', '-c', script, str(TOOLS), str(path), str(info)])
    ids = {}
    try:
        until(info.exists)
        ids = json.loads(info.read_text())
        until(lambda: count(path) >= 2)
        owner.kill()
        owner.wait(timeout=3)
        time.sleep(.5)
        assert_quiet(path)
    finally:
        if owner.poll() is None:
            owner.kill(); owner.wait(timeout=3)
        for pid in ids.values():
            cleanup_fixture(pid, path)


def test_suspended_fake_process_is_not_reported_stopped(tmp_path):
    path = tmp_path / 'ticks'
    lab = LeaseLab(path)
    worker = None
    try:
        worker = lab.start()['worker_pid']
        until(lambda: count(path) >= 2)
        os.kill(worker, signal.SIGSTOP)
        until(lambda: Path(f'/proc/{worker}/stat').read_text().split(') ')[1].startswith('T'))
        result = lab.revoke()
        assert result == {'status': 'revoked', 'fake_process_exited': False}
        os.kill(worker, signal.SIGCONT)
        time.sleep(.5)
        assert_quiet(path)
    finally:
        if worker:
            try:
                os.kill(worker, signal.SIGCONT)
            except ProcessLookupError:
                pass
            cleanup_fixture(worker, path)
        lab.close()
