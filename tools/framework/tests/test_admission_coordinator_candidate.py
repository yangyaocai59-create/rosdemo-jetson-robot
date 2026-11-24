"""Run only inert marker-writing subprocesses, with no ROS or robot devices."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

TOOLS = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / 'fixtures'
sys.path[:0] = [str(TOOLS), str(FIXTURES)]
from framework.spawn_gate_candidate import SpawnGate
from admission_coordinator import InertAdmission


def _fixture(tmp_path, factory=SpawnGate, lifetime=3):
    marker = tmp_path / 'marker'
    admission = InertAdmission('request-id', 'private-nonce', marker,
                               time.monotonic_ns() + int(lifetime * 1e9), factory)
    return admission, marker


def test_cancel_during_blocked_spawn_closes_gate_before_commit(tmp_path):
    created, release = threading.Event(), threading.Event()
    holder = []
    def delayed_factory(argv, deadline):
        gate = SpawnGate(argv, deadline)
        holder.append(gate)
        created.set()
        assert release.wait(3)
        return gate
    admission, marker = _fixture(tmp_path, delayed_factory)
    result = []
    worker = threading.Thread(target=lambda: result.append(admission.spawn()))
    worker.start()
    try:
        assert created.wait(2)
        assert admission.cancel('request-id', 'other-nonce') == 'identity_mismatch'
        assert admission.cancel('request-id', 'private-nonce') == 'cancelled'
    finally:
        release.set()
        worker.join(3)
    assert result == ['cancelled']
    assert admission.commit() == 'cancelled'
    assert holder[0].process.wait(timeout=3) == 125
    assert not marker.exists()


def test_deadline_during_blocked_spawn_denies_exec(tmp_path):
    created, release = threading.Event(), threading.Event()
    holder = []
    def delayed_factory(argv, deadline):
        gate = SpawnGate(argv, deadline)
        holder.append(gate)
        created.set()
        assert release.wait(3)
        return gate
    admission, marker = _fixture(tmp_path, delayed_factory, lifetime=.25)
    result = []
    worker = threading.Thread(target=lambda: result.append(admission.spawn()))
    worker.start()
    try:
        assert created.wait(2)
        assert holder[0].process.wait(timeout=2) == 124
    finally:
        release.set()
        worker.join(3)
    assert result == ['expired'] and admission.commit() == 'expired'
    assert not marker.exists()


def test_competing_commit_and_scoped_cancel_have_single_winner(tmp_path):
    admission, marker = _fixture(tmp_path)
    assert admission.spawn() == 'pending'
    barrier = threading.Barrier(3)
    results = {}
    def commit():
        barrier.wait();results['commit'] = admission.commit()
    def cancel():
        barrier.wait();results['cancel'] = admission.cancel('request-id', 'private-nonce')
    threads = [threading.Thread(target=fn) for fn in (commit, cancel)]
    for thread in threads: thread.start()
    barrier.wait()
    for thread in threads: thread.join(3)
    assert all(not thread.is_alive() for thread in threads)
    code = admission._gate.process.wait(timeout=3)
    if results['commit'] == 'committed':
        assert results['cancel'] == 'committed_stop_unconfirmed'
        assert code == 0 and marker.exists()
    else:
        assert results == {'cancel':'cancelled', 'commit':'cancelled'}
        assert code == 125 and not marker.exists()


def test_dead_child_cannot_be_reported_as_successful_commit(tmp_path):
    admission, marker = _fixture(tmp_path)
    assert admission.spawn() == 'pending'
    admission._gate.process.kill()
    admission._gate.process.wait(timeout=3)
    assert admission.commit() == 'grant_failed'
    assert not marker.exists()


def test_cancel_before_spawn_and_wrong_request_are_scoped(tmp_path):
    admission, marker = _fixture(tmp_path)
    assert admission.cancel('different-request', 'private-nonce') == 'identity_mismatch'
    assert admission.cancel('request-id', 'private-nonce') == 'cancelled'
    assert admission.spawn() == 'cancelled'
    assert not marker.exists()


def test_killed_parent_before_commit_fails_closed(tmp_path):
    marker = tmp_path / 'marker'
    pidfile = tmp_path / 'child.pid'
    ready = tmp_path / 'ready'
    program = '''import pathlib,sys,time
sys.path[:0]=sys.argv[1:3]
from framework.spawn_gate_candidate import SpawnGate
from admission_coordinator import InertAdmission
a=InertAdmission('r','n',sys.argv[3],time.monotonic_ns()+5_000_000_000,SpawnGate)
assert a.spawn()=='pending'
pathlib.Path(sys.argv[4]).write_text(str(a._gate.process.pid))
pathlib.Path(sys.argv[5]).touch()
time.sleep(30)
'''
    parent = subprocess.Popen([sys.executable, '-c', program, str(TOOLS), str(FIXTURES),
                               str(marker), str(pidfile), str(ready)])
    try:
        end = time.monotonic() + 3
        while not ready.exists() and time.monotonic() < end: time.sleep(.01)
        assert ready.exists()
        parent.kill();parent.wait(timeout=3)
        pid = int(pidfile.read_text())
        end = time.monotonic() + 3
        while time.monotonic() < end:
            try:
                stat = Path(f'/proc/{pid}/stat').read_text()
                if stat[stat.rfind(')')+2:].split()[0] == 'Z': break
            except FileNotFoundError: break
            time.sleep(.01)
        else: pytest.fail('inert child did not exit after parent SIGKILL')
        assert not marker.exists()
    finally:
        if parent.poll() is None: parent.kill();parent.wait(timeout=3)


def test_after_commit_parent_death_does_not_revoke_permit(tmp_path):
    marker = tmp_path / 'marker'
    pidfile = tmp_path / 'child.pid'
    ready = tmp_path / 'ready'
    program = '''import os,pathlib,signal,sys,time
sys.path[:0]=sys.argv[1:3]
from framework.spawn_gate_candidate import SpawnGate
from admission_coordinator import InertAdmission
a=InertAdmission('r','n',sys.argv[3],time.monotonic_ns()+8_000_000_000,SpawnGate)
assert a.spawn()=='pending'
pid=a._gate.process.pid
os.kill(pid,signal.SIGSTOP)
assert a.commit()=='committed'
pathlib.Path(sys.argv[4]).write_text(str(pid))
pathlib.Path(sys.argv[5]).touch()
time.sleep(30)
'''
    parent = subprocess.Popen([sys.executable, '-c', program, str(TOOLS), str(FIXTURES),
                               str(marker), str(pidfile), str(ready)])
    pid = None
    try:
        end = time.monotonic() + 3
        while not ready.exists() and time.monotonic() < end: time.sleep(.01)
        assert ready.exists()
        pid = int(pidfile.read_text())
        parent.kill();parent.wait(timeout=3)
        os.kill(pid, signal.SIGCONT)
        end = time.monotonic() + 4
        while not marker.exists() and time.monotonic() < end: time.sleep(.01)
        assert marker.exists(), 'committed permit is not revoked by parent death'
    finally:
        if parent.poll() is None: parent.kill();parent.wait(timeout=3)
        if pid is not None and not marker.exists():
            try: os.kill(pid, signal.SIGKILL)
            except ProcessLookupError: pass
