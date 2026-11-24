import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from runtime.navigation_tap import OwnedReadOnlyTap,tap_command,observation_topics


def receipt(tmp_path):
    child=tmp_path/'velocity_source_tap'
    child.write_text('#!/usr/bin/python3\nimport time\ntime.sleep(20)\n');child.chmod(0o700)
    return dict(attestation='launcher_attested',component='velocity_source_tap',executable=str(child),
        sha256=hashlib.sha256(child.read_bytes()).hexdigest())


def make(tmp_path,**ports):
    history=[];event=threading.Event()
    defaults=dict(source_session='source',graph_ready=lambda _:True,
        attach=lambda _:history.append('attached'),detach=lambda _:history.append('detached'))
    defaults.update(ports)
    tap=OwnedReadOnlyTap(receipt(tmp_path),**defaults)
    return tap,event,history


def wait(predicate):
    end=time.monotonic()+3
    while time.monotonic()<end:
        if predicate():return
        time.sleep(.01)
    raise AssertionError('owned inert tap deadline')


def test_one_owned_read_only_child_is_reaped_on_event_without_velocity_output(tmp_path):
    tap,stop,events=make(tmp_path)
    tap.start(stop);tap.wait_ready()
    assert tap.ready() and events==['attached']
    assert '/cmd_vel' not in tap.command
    stop.set();assert tap.done.wait(3)
    assert tap.snapshot()['owned_group_gone'] is True and events==['attached','detached']
    assert tap.snapshot()['state']=='CLOSED'
    with pytest.raises(AuthorityError):tap.start(threading.Event())


def test_cancellation_during_graph_inspection_does_not_attach_after_stop(tmp_path):
    entered=threading.Event();release=threading.Event()
    def slow(_):entered.set();assert release.wait(2);return True
    tap,stop,events=make(tmp_path,graph_ready=slow)
    try:
        tap.start(stop);assert entered.wait(1)
        began=time.monotonic();stop.set();assert time.monotonic()-began<.05
        release.set();assert tap.done.wait(3)
        assert not events and tap.group_gone is True
    finally:stop.set();release.set();tap.done.wait(3)


def test_late_graph_success_after_deadline_does_not_attach(tmp_path):
    def slow(_):time.sleep(.2);return True
    tap,stop,events=make(tmp_path,graph_ready=slow,startup_timeout_s=.1)
    tap.start(stop);assert tap.done.wait(3)
    assert not events and tap.reason=='TAP_GRAPH_TIMEOUT' and tap.group_gone


def test_discovery_change_stops_and_reaps_without_respawn(tmp_path):
    healthy=[True]
    tap,stop,events=make(tmp_path,graph_ready=lambda _:healthy[0])
    tap.start(stop);tap.wait_ready();pid=tap.process.pid
    healthy[0]=False;assert tap.done.wait(3)
    assert tap.process.pid==pid and tap.reason=='TAP_GRAPH_CHANGED' and tap.group_gone
    assert events==['attached','detached']


def test_process_death_never_remains_ready_and_does_not_signal_reused_group(tmp_path,monkeypatch):
    tap,stop,events=make(tmp_path)
    tap.start(stop);tap.wait_ready();tap.process.terminate();tap.process.wait(timeout=2)
    signals=[];original=os.killpg
    def observe(pid,sig):
        if sig:signals.append((pid,sig))
        return original(pid,sig)
    monkeypatch.setattr(os,'killpg',observe)
    assert tap.done.wait(3)
    assert tap.reason=='TAP_PROCESS_EXITED' and not tap.ready() and not signals


def test_bytes_changed_after_attestation_are_rejected_before_spawn(tmp_path):
    row=receipt(tmp_path);Path(row['executable']).write_text('#!/bin/bash\nexit 0\n')
    with pytest.raises(ValueError,match='changed'):
        tap_command(row,source_session='source',tap_instance_id='tap',raw_topic='/test/raw',guarded_topic='/test/guard',sample_topic='/test/sample')


@pytest.mark.parametrize('topics',[('/cmd_vel','/guard','/sample'),('/raw','/raw','/sample'),('/raw','/guard','relative'),('/raw;echo','/guard','/sample')])
def test_real_final_or_ambiguous_topics_are_rejected(topics):
    with pytest.raises(ValueError):observation_topics(*topics)


def test_cancel_while_spawn_returns_late_still_reaps_registered_child(tmp_path):
    entered=threading.Event();release=threading.Event()
    def spawn(*args,**kwargs):entered.set();assert release.wait(2);return subprocess.Popen(*args,**kwargs)
    tap,stop,events=make(tmp_path,spawn=spawn)
    try:
        tap.start(stop);assert entered.wait(1);stop.set();release.set();assert tap.done.wait(3)
        assert not events and tap.group_gone is True and tap.process.poll() is not None
    finally:stop.set();release.set();tap.done.wait(3)


def test_attach_failure_still_runs_idempotent_detach_and_reaps_child(tmp_path):
    events=[]
    def attach(_):events.append('partial-allocation');raise RuntimeError('fixture attach failure')
    tap,stop,_=make(tmp_path,attach=attach,detach=lambda _:events.append('cleanup'))
    tap.start(stop);assert tap.done.wait(3)
    assert events==['partial-allocation','cleanup'] and tap.group_gone is True
    assert tap.reason=='TAP_LIFECYCLE_FAILED'
