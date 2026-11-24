"""Audio process lifecycle tests using inert Python processes, never devices."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / 'tasks'))
from voice_bridge import VoiceBridge
from speech_output import SpeechOutput, SpeechPreempted


def _child_tree(pidfile):
    # The descendant ignores TERM and closes inherited pipes, so a leader-only
    # wait would incorrectly look complete while the descendant is still alive.
    descendant = (
        'import os,signal,time; '
        'signal.signal(signal.SIGTERM,signal.SIG_IGN); '
        f'open({str(pidfile)!r},"w").write(str(os.getpid())); '
        'time.sleep(30)'
    )
    leader = (
        'import subprocess,sys,time; '
        f'subprocess.Popen([sys.executable,"-c",{descendant!r}],'
        'stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); '
        'time.sleep(30)'
    )
    return [sys.executable, '-c', leader]


def _wait_for_file(path):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return int(path.read_text())
        time.sleep(.01)
    pytest.fail('inert descendant did not start')


def _is_running(pid):
    try:
        # A zombie has already stopped; only its parent can reap it.
        stat = Path(f'/proc/{pid}/stat').read_text()
        return stat[stat.rfind(')') + 2:].split()[0] != 'Z'
    except (FileNotFoundError,ProcessLookupError):
        return False


@pytest.mark.parametrize('error', [FileNotFoundError,ProcessLookupError])
def test_process_disappearing_during_stat_read_is_stopped(monkeypatch,error):
    def vanished(*args,**kwargs):raise error('process disappeared')
    monkeypatch.setattr(Path,'read_text',vanished)
    assert not _is_running(12345)


def test_unreadable_process_is_not_assumed_stopped(monkeypatch):
    def denied(*args,**kwargs):raise PermissionError('not observable')
    monkeypatch.setattr(Path,'read_text',denied)
    with pytest.raises(PermissionError):_is_running(12345)


def _wait_stopped(pid):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if not _is_running(pid):
            return
        time.sleep(.01)
    pytest.fail(f'inert descendant {pid} survived cleanup')


def test_recording_shutdown_cancels_owned_descendant_and_rejects_new_listen(tmp_path):
    pidfile = tmp_path / 'recorder.pid'
    bridge = VoiceBridge()
    bridge.run = lambda args, **kwargs: bridge._run_owned(_child_tree(pidfile), **kwargs)
    errors = []
    def listen():
        try:
            bridge.listen()
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=listen)
    thread.start()
    pid = None
    try:
        pid = _wait_for_file(pidfile)
        bridge.request_stop()
        assert bridge.close(timeout=3)
        thread.join(3)
        assert not thread.is_alive() and errors and isinstance(errors[0], RuntimeError)
        assert not bridge.lock.locked() and not bridge.listening
        _wait_stopped(pid)
        with pytest.raises(RuntimeError, match='关闭'):
            bridge.listen()
    finally:
        bridge.request_stop()
        thread.join(4)
        if pid and _is_running(pid):
            os.kill(pid, signal.SIGKILL)


def test_normal_leader_exit_with_surviving_group_locks_audio_without_signalling_reused_group(tmp_path):
    pidfile=tmp_path/'survivor.pid'
    descendant='import os,time; open('+repr(str(pidfile))+',"w").write(str(os.getpid())); time.sleep(30)'
    leader=('import subprocess,sys,json; subprocess.Popen([sys.executable,"-c",'+repr(descendant)+'], '
            'stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); '
            'print(json.dumps({"motion_submitted":False}))')
    bridge=VoiceBridge()
    bridge.run=lambda args,**kwargs:bridge._run_owned([sys.executable,'-c',leader],**kwargs)
    pid=None
    try:
        with pytest.raises(RuntimeError,match='清理未确认'):bridge.listen()
        pid=_wait_for_file(pidfile)
        assert _is_running(pid) and bridge.audio.snapshot()['state']=='ERROR'
        assert not bridge.lock.locked()
    finally:
        if pid and _is_running(pid):os.kill(pid,signal.SIGKILL)


@pytest.mark.parametrize('cause', ['timeout', 'preemption', 'shutdown'])
def test_speech_stops_owned_descendant_on_all_exit_paths(tmp_path, cause):
    class Manager:
        sequence = 0
    output = SpeechOutput(Manager(), threading.Lock())
    pidfile = tmp_path / 'audio-child.pid'
    failures = []
    def run():
        try:
            output.run_child(_child_tree(pidfile), check=True, capture_output=True,
                             timeout=.8 if cause == 'timeout' else 10,
                             preempt_check=lambda: cause == 'preemption' and pidfile.exists())
        except Exception as exc:
            failures.append(exc)
    thread = threading.Thread(target=run)
    thread.start()
    pid = None
    try:
        pid = _wait_for_file(pidfile)
        if cause == 'shutdown':
            output.request_stop()
        thread.join(4)
        assert not thread.is_alive()
        assert len(failures) == 1
        assert isinstance(failures[0], SpeechPreempted if cause == 'preemption' else subprocess.TimeoutExpired)
        _wait_stopped(pid)
    finally:
        output.request_stop()
        thread.join(4)
        if pid and _is_running(pid):
            os.kill(pid, signal.SIGKILL)
