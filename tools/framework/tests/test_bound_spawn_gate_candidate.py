"""Inert temporary launchers only; no ROS or device access."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.bound_spawn_gate_candidate import BoundSpawnGate, _fixed_argv


def launcher(tmp_path):
    script = tmp_path / 'launcher.sh'
    script.write_text('''#!/bin/bash
printf '%s' "$FIXTURE_VALUE" > "$FIXTURE_MARKER"
printf 'environment=%s\\n' "$FIXTURE_VALUE"
''')
    marker = tmp_path / 'marker'
    env = dict(os.environ, FIXTURE_MARKER=str(marker), FIXTURE_VALUE='inherited-env')
    return str(script), marker, env


def new_gate(path, seconds=4):
    return BoundSpawnGate(path, 'search', time.monotonic_ns()+int(seconds*1e9))


def test_fixed_launcher_log_env_process_group_and_one_commit(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path)
    with (tmp_path/'log').open('wb') as output:
        child = gate.spawn(env=env, stdout=output)
        assert not marker.exists()
        assert os.getpgid(child.pid) == child.pid
        assert gate.grant() and not gate.grant() and not gate.cancel()
        assert child.wait(timeout=4) == 0
    assert marker.read_text() == 'inherited-env'
    assert (tmp_path/'log').read_text() == 'environment=inherited-env\n'
    assert child.pid > 0


def test_cancel_during_blocked_popen_closes_child_permit_before_return(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path)
    spawned, unblock = threading.Event(), threading.Event()
    box = {}
    def delayed_spawn(*args, **kwargs):
        box['child'] = subprocess.Popen(*args, **kwargs)
        spawned.set()
        assert unblock.wait(4)
        return box['child']
    def worker():
        box['returned'] = gate.spawn(env=env, stdout=subprocess.DEVNULL, spawn=delayed_spawn)
    thread = threading.Thread(target=worker)
    thread.start()
    try:
        assert spawned.wait(3)
        assert gate.cancel()
        assert box['child'].wait(timeout=3) == 125
        assert not marker.exists()
        assert not gate.grant()
    finally:
        unblock.set();thread.join(timeout=3)
    assert not thread.is_alive() and box['returned'] is box['child']


def test_expiry_while_popen_blocked_exits_without_permit(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path, .4)
    spawned, unblock = threading.Event(), threading.Event()
    box = {}
    def delayed_spawn(*args, **kwargs):
        box['child'] = subprocess.Popen(*args, **kwargs)
        spawned.set();assert unblock.wait(4)
        return box['child']
    thread = threading.Thread(target=lambda: gate.spawn(env=env, stdout=subprocess.DEVNULL, spawn=delayed_spawn))
    thread.start()
    try:
        assert spawned.wait(2)
        assert box['child'].wait(timeout=3) == 124
        assert not marker.exists()
    finally:
        unblock.set();thread.join(timeout=3)
    assert not thread.is_alive() and gate.state == 'expired' and not gate.grant()


def test_cancel_before_spawn_creates_no_child(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path)
    assert gate.cancel()
    with pytest.raises(RuntimeError):
        gate.spawn(env=env, stdout=subprocess.DEVNULL, spawn=lambda *a,**k:pytest.fail('spawn called'))
    assert not marker.exists()


def test_concurrent_grant_cancel_are_serialized(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path)
    child = gate.spawn(env=env, stdout=subprocess.DEVNULL)
    start = threading.Barrier(3);results = {}
    def call(name):
        start.wait();results[name] = getattr(gate, name)()
    threads = [threading.Thread(target=call,args=(name,)) for name in ('grant','cancel')]
    for thread in threads:thread.start()
    start.wait()
    for thread in threads:thread.join(3)
    assert sum(results.values()) == 1
    code = child.wait(timeout=4)
    assert (code == 0 and marker.exists()) if results['grant'] else (code == 125 and not marker.exists())


def test_fixed_operation_rejects_command_or_bad_mapping(tmp_path):
    path, _, _ = launcher(tmp_path)
    with pytest.raises(ValueError):_fixed_argv(path, 'arbitrary', None)
    with pytest.raises(ValueError):_fixed_argv('relative', 'search')
    with pytest.raises(ValueError):_fixed_argv(path, 'search', {'arg':'x'})
    mapping={'output':str(tmp_path/'map'),'mode':'rectangle','forward':6,'left':1,'right':9}
    assert _fixed_argv(path, 'mapping-adapter', mapping)[-6:] == ('--forward','6','--left','1','--right','9')
    with pytest.raises(ValueError):_fixed_argv(path, 'mapping-adapter', dict(mapping, left=float('nan')))
    with pytest.raises(ValueError):_fixed_argv(path, 'mapping-adapter', dict(mapping, output='relative'))


def test_prepared_mapping_execs_native_entry_without_shell_or_user_arguments(tmp_path):
    path=str(tmp_path/'room_mapper_managed')
    assert _fixed_argv(path,'mapping-task')==(path,)
    with pytest.raises(ValueError):_fixed_argv(path,'mapping-task',{})
    with pytest.raises(ValueError):_fixed_argv(str(tmp_path/'arbitrary'),'mapping-task')


def test_spawn_failure_closes_permit_and_cannot_be_reused(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path)
    def failed_spawn(*a, **k):raise OSError('fixture spawn failure')
    with pytest.raises(OSError):gate.spawn(env=env, stdout=subprocess.DEVNULL, spawn=failed_spawn)
    assert gate.state == 'spawn_failed' and not gate.grant() and not marker.exists()


def test_parent_killed_while_spawn_blocked_closes_pending_permit(tmp_path):
    path, marker, env = launcher(tmp_path)
    child_pidfile = tmp_path/'pending-child.pid'
    tools_dir = str(Path(__file__).resolve().parents[2])
    parent_script = tmp_path/'coordinator.py'
    parent_script.write_text("""import os, pathlib, subprocess, sys, threading, time
sys.path.insert(0,sys.argv[1])
from framework.bound_spawn_gate_candidate import BoundSpawnGate
gate=BoundSpawnGate(sys.argv[2],'search',time.monotonic_ns()+4_000_000_000)
def delayed(*args,**kwargs):
 child=subprocess.Popen(*args,**kwargs)
 pathlib.Path(sys.argv[3]).write_text(str(child.pid))
 threading.Event().wait(10)
 return child
gate.spawn(env=dict(os.environ),stdout=subprocess.DEVNULL,spawn=delayed)
""")
    parent = subprocess.Popen([sys.executable,'-I',str(parent_script),tools_dir,path,str(child_pidfile)], env=env)
    try:
        until=time.monotonic()+3
        while not child_pidfile.exists() and time.monotonic()<until:time.sleep(.01)
        assert child_pidfile.exists()
        pid=int(child_pidfile.read_text())
        parent.kill();parent.wait(timeout=3)
        until=time.monotonic()+3
        while time.monotonic()<until:
            try:
                stat=Path(f'/proc/{pid}/stat').read_text()
                if stat[stat.rfind(')')+2:].split()[0]=='Z':break
            except FileNotFoundError:break
            time.sleep(.01)
        else:pytest.fail('pending child did not exit after parent death')
        assert not marker.exists()
    finally:
        if parent.poll() is None:parent.kill();parent.wait(timeout=3)


def test_cancel_after_permit_does_not_claim_child_stopped(tmp_path):
    path, marker, env = launcher(tmp_path)
    gate = new_gate(path)
    child = gate.spawn(env=env, stdout=subprocess.DEVNULL)
    assert gate.grant()
    assert not gate.cancel()
    assert child.wait(timeout=3) == 0 and marker.exists()
