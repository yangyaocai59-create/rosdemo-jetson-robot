"""Inert children only; no ROS, device, audio, or robot process is started."""
import fcntl
import json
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
from framework.spawn_gate_candidate import SpawnGate


def marker_argv(tmp_path):
    marker = tmp_path / 'exec_marker.json'
    script = tmp_path / 'fixture.py'
    script.write_text('''import json, os, pathlib, sys
pipes=[]
for fd in os.listdir('/proc/self/fd'):
 try:
  target=os.readlink('/proc/self/fd/'+fd)
  if target.startswith('pipe:'):pipes.append(fd)
 except FileNotFoundError:pass
pathlib.Path(sys.argv[1]).write_text(json.dumps({'pid':os.getpid(),'pgid':os.getpgrp(),'pipe_fds':pipes}))
''')
    return (sys.executable, '-I', str(script), str(marker)), marker


def _assert_stopped(pid):
    end=time.monotonic()+4
    while time.monotonic()<end:
        try:
            stat=Path(f'/proc/{pid}/stat').read_text()
            if stat[stat.rfind(')')+2:].split()[0]=='Z':return
        except (FileNotFoundError, ProcessLookupError):return
        time.sleep(.01)
    pytest.fail('inert gate child remained alive')


def _wait_suspended(pid):
    end=time.monotonic()+3
    while time.monotonic()<end:
        stat=Path(f'/proc/{pid}/stat').read_text()
        if stat[stat.rfind(')')+2:].split()[0] in ('T','t'):return
        time.sleep(.005)
    pytest.fail('inert gate child did not stop for deadline test')


def test_grant_once_executes_exact_argv_without_inherited_pipe(tmp_path):
    argv,marker=marker_argv(tmp_path)
    gate=SpawnGate(argv,time.monotonic_ns()+3_000_000_000)
    assert fcntl.fcntl(gate._write_fd,fcntl.F_GETFD)&fcntl.FD_CLOEXEC
    assert gate.grant() and not gate.grant() and not gate.cancel()
    assert gate.process.wait(timeout=4)==0
    data=json.loads(marker.read_text())
    assert data['pid']==data['pgid']==gate.process.pid
    assert data['pipe_fds']==[]


def test_cancel_pending_rejects_exec_and_does_not_touch_other_process(tmp_path):
    argv,marker=marker_argv(tmp_path)
    other_script=tmp_path/'unrelated.py';other_marker=tmp_path/'unrelated.marker'
    other_script.write_text('import pathlib,sys,time;pathlib.Path(sys.argv[1]).write_text("started");time.sleep(3)')
    other=subprocess.Popen([sys.executable,'-I',str(other_script),str(other_marker)],start_new_session=True)
    gate=SpawnGate(argv,time.monotonic_ns()+2_000_000_000)
    try:
        end=time.monotonic()+2
        while not other_marker.exists() and time.monotonic()<end:time.sleep(.01)
        assert other_marker.exists()
        assert gate.cancel() and not gate.cancel() and not gate.grant()
        assert gate.process.wait(timeout=3)==125
        assert not marker.exists() and other.poll() is None
    finally:
        other.terminate();other.wait(timeout=3)


def test_expired_gate_never_executes(tmp_path):
    argv,marker=marker_argv(tmp_path)
    gate=SpawnGate(argv,time.monotonic_ns()+200_000_000)
    assert gate.process.wait(timeout=3)==124
    assert not gate.grant() and not marker.exists()


def test_child_rechecks_deadline_if_permit_was_sent_while_suspended(tmp_path):
    argv,marker=marker_argv(tmp_path)
    gate=SpawnGate(argv,time.monotonic_ns()+500_000_000)
    try:
        gate.process.send_signal(signal.SIGSTOP);_wait_suspended(gate.process.pid)
        assert gate.grant()
        time.sleep(.6)
        gate.process.send_signal(signal.SIGCONT)
        assert gate.process.wait(timeout=3)==124
        assert not marker.exists()
    finally:
        if gate.process.poll() is None:
            gate.process.send_signal(signal.SIGCONT);gate.process.kill();gate.process.wait(timeout=3)


def test_parent_exit_before_grant_closes_pipe_and_child_does_not_exec(tmp_path):
    argv,marker=marker_argv(tmp_path)
    pidfile=tmp_path/'child.pid'
    program='''import os,pathlib,sys,time
sys.path.insert(0,sys.argv[1])
from framework.spawn_gate_candidate import SpawnGate
gate=SpawnGate(tuple(sys.argv[3:]),time.monotonic_ns()+4_000_000_000)
pathlib.Path(sys.argv[2]).write_text(str(gate.process.pid))
os._exit(0)
'''
    parent=subprocess.run([sys.executable,'-c',program,str(TOOLS),str(pidfile),*argv],timeout=3)
    assert parent.returncode==0
    _assert_stopped(int(pidfile.read_text()))
    assert not marker.exists()


def test_competing_cancel_and_grant_have_one_winner(tmp_path):
    argv,marker=marker_argv(tmp_path)
    gate=SpawnGate(argv,time.monotonic_ns()+3_000_000_000)
    barrier=threading.Barrier(3);results=[]
    def invoke(name):
        barrier.wait();results.append((name,getattr(gate,name)()))
    workers=[threading.Thread(target=invoke,args=(name,)) for name in ('grant','cancel')]
    for worker in workers:worker.start()
    barrier.wait()
    for worker in workers:worker.join(2)
    assert all(not worker.is_alive() for worker in workers)
    assert sum(ok for _,ok in results)==1
    code=gate.process.wait(timeout=3)
    assert (code==0 and marker.exists()) if dict(results)['grant'] else (code==125 and not marker.exists())


def test_rejects_unbounded_or_untrusted_argument_shapes():
    now=time.monotonic_ns()
    for argv,deadline in [(['relative-command'],now+1_000_000_000),
                          (['/bin/true','bad\0argument'],now+1_000_000_000),
                          (['/bin/true'],now-1),(['/bin/true'],now+601_000_000_000)]:
        with pytest.raises(ValueError):SpawnGate(argv,deadline)
