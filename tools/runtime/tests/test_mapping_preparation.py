"""Owned preparation lifecycle; fake ports and one inert real OS child."""
import copy
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'src/rosdemo_localization_context'))
from framework.authority_protocol import AuthorityError
from framework.localization_epoch import LocalizationContextAuthority
from rosdemo_localization_context.coordinator import LocalizationChangeCoordinator
from runtime.mapping_preparation import MappingPreparationOwner
from runtime.manager import Runtime


TICKET=dict(change_id='change',epoch_seq=1,operation='initialize_mapping')


class Child:
    pid=987654
    def __init__(self):self.code=None;self.polls=0
    def poll(self):self.polls+=1;return self.code


def make(tmp_path):
    now=[10.];child=Child();events=[]
    def zero(ticket):
        events.append('zero')
        return dict(schema_version=1,change_id=ticket['change_id'],boot_id='boot',
            authority_generation='authority',generated_monotonic_s=now[0],final_output_zero=True,
            nonzero_authorized=False,stopped_verified=True,producer_quiescent=True)
    def spawn(session):events.append('spawn');return child
    def finish(process):
        events.append('finish')
        if process is None:return dict(created=False,cleanup_verified=True)
        process.code=0
        return dict(created=True,leader_exited=True,process_group_gone=True,cleanup_verified=True)
    owner=MappingPreparationOwner(boot_id='boot',spawn_paused=spawn,ready_probe=lambda session,pid:True,
        zero_supplier=zero,invalidate_context=lambda ticket:True,finish=finish,clock=lambda:now[0])
    runtime=Runtime(tmp_path/'runtime','unused.sh',lambda kind:pytest.fail('legacy probe'),
        spawn=lambda *a,**kw:pytest.fail('legacy launch'),scan=lambda:[])
    runtime.attach_mapping_preparation(owner)
    return runtime,owner,now,child,events


def test_runtime_registers_owned_child_blocks_switch_and_requires_explicit_cleanup(tmp_path):
    r,o,now,p,events=make(tmp_path);receipt=r.prepare_mapping(TICKET)
    assert receipt['zero_only'] is True and events==['zero','spawn','zero']
    assert r.status()['mapping_preparation']['registered_process_id']==p.pid
    with pytest.raises(RuntimeError):r.switch('search')
    with pytest.raises(RuntimeError):r.close()
    with pytest.raises(AuthorityError):r.prepare_mapping(TICKET)
    assert events.count('spawn')==1
    r.cancel_mapping_preparation();assert o.snapshot()['state']=='CANCELLED'
    o.close();assert events[-2:]==['zero','finish']
    polls=p.polls;r.status();assert p.polls==polls
    r.switch('standby');r.close()
    assert not o.snapshot()['unresolved']


@pytest.mark.parametrize('where',['spawn','probe','zero'])
def test_late_success_never_prepared_and_retains_child(tmp_path,where):
    r,o,now,p,events=make(tmp_path);o.timeout=.1
    if where=='spawn':
        original=o.spawn
        def slow(*args):result=original(*args);now[0]+=.11;return result
        o.spawn=slow
    elif where=='probe':
        def slow(*args):now[0]+=.11;return True
        o.probe=slow
    else:
        original=o.zero
        def slow(*args):
            if 'spawn' in events:now[0]+=.11
            return original(*args)
        o.zero=slow
    with pytest.raises(AuthorityError,match='TIMEOUT'):r.prepare_mapping(TICKET)
    assert o.process is p and o.snapshot()['state']=='FAULT'
    with pytest.raises(AuthorityError):r.prepare_mapping(dict(TICKET,change_id='another'))
    assert events.count('spawn')==1


def test_cancel_during_slow_spawn_returns_promptly_retains_late_handle_and_blocks_cleanup(tmp_path):
    r,o,now,p,events=make(tmp_path);entered=threading.Event();release=threading.Event();errors=[]
    def spawn(session):entered.set();assert release.wait(2);return p
    o.spawn=spawn
    def run():
        try:r.prepare_mapping(TICKET)
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=run);worker.start();assert entered.wait(1)
    try:
        assert r.cancel_startup() is True
        assert r.status()['mapping_preparation']['working'] is True
        with pytest.raises(AuthorityError,match='STILL_WORKING'):o.close()
        with pytest.raises(RuntimeError):r.switch('standby')
        with pytest.raises(RuntimeError):r.close()
    finally:release.set();worker.join(2)
    assert not worker.is_alive() and errors and 'CANCELLED' in str(errors[0])
    assert o.process is p
    o.close();assert o.snapshot()['state']=='CLOSED'


def test_cancel_before_start_has_no_side_effect(tmp_path):
    r,o,now,p,events=make(tmp_path);r.cancel_mapping_preparation()
    with pytest.raises(AuthorityError,match='CANCELLED'):r.prepare_mapping(TICKET)
    assert not events


@pytest.mark.parametrize('bad',['raise','missing','invalid'])
def test_uncertain_spawn_cannot_be_declared_no_child_and_released(tmp_path,bad):
    r,o,now,p,events=make(tmp_path)
    def spawn(session):
        if bad=='raise':raise OSError('unknown launch result')
        return None if bad=='missing' else object()
    o.spawn=spawn
    with pytest.raises((AuthorityError,OSError)):r.prepare_mapping(TICKET)
    with pytest.raises(AuthorityError,match='SPAWN_UNCERTAIN'):o.close()
    assert o.snapshot()['unresolved'] and 'finish' not in events


@pytest.mark.parametrize('bad',['zero','group','exited','probe_type','dead_child','context'])
def test_unknown_or_incorrect_facts_keep_ownership(tmp_path,bad):
    r,o,now,p,events=make(tmp_path)
    if bad=='probe_type':o.probe=lambda *a:1
    if bad=='dead_child':p.code=1
    if bad in ('probe_type','dead_child'):
        with pytest.raises((AuthorityError,ValueError)):r.prepare_mapping(TICKET)
        assert o.snapshot()['unresolved'];return
    r.prepare_mapping(TICKET)
    if bad=='context':o.invalidate=lambda ticket:False
    elif bad=='zero':
        original=o.zero
        o.zero=lambda ticket:dict(original(ticket),final_output_zero=False)
    else:
        o.finish=lambda process:dict(created=True,leader_exited=bad!='exited',process_group_gone=bad!='group',cleanup_verified=True)
    with pytest.raises(AuthorityError):o.close()
    assert o.snapshot()['unresolved'] and o.process is p


def test_runtime_refuses_legacy_stack_or_external_process_before_spawn(tmp_path):
    r,o,now,p,events=make(tmp_path)
    r.scan=lambda:[dict(pid=123,group=123,name='external')]
    with pytest.raises(RuntimeError):r.prepare_mapping(TICKET)
    r.scan=lambda:[];r.children['stack']=dict(process=p)
    with pytest.raises(RuntimeError):r.prepare_mapping(TICKET)
    assert not events


def test_existing_coordinator_uses_runtime_owner_and_keeps_idempotency(tmp_path):
    r,o,now,p,events=make(tmp_path)
    ctx=LocalizationContextAuthority('boot',revoke=lambda old:None)
    c=LocalizationChangeCoordinator(ctx,stop_evidence=o.zero,apply_native=lambda *a:pytest.fail('native load'),
        mode='mapping',prepare_mapping=r.prepare_mapping,observe_mapping=lambda s:None,
        mapping_confirmation=r.mapping_confirmation,mapping_admission=r.mapping_admission,
        reserve_mapping=r.reserve_mapping,finish_mapping=r.finish_mapping,clock=lambda:now[0])
    row=c.initialize_mapping(request_id='request')
    assert row['state']=='VERIFYING' and row['native_ack']['session_id']==o.session
    assert c.initialize_mapping(request_id='request')==row and events.count('spawn')==1
    c.close();r.cancel_mapping_preparation();o.close()


def test_owned_real_inert_child_is_reaped_by_original_owner(tmp_path):
    child=None
    def zero(ticket):
        return dict(schema_version=1,change_id=ticket['change_id'],boot_id='boot',authority_generation='authority',
            generated_monotonic_s=time.monotonic(),final_output_zero=True,nonzero_authorized=False,
            stopped_verified=True,producer_quiescent=True)
    def spawn(session):
        nonlocal child
        child=subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(30)'],
            start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return child
    owner=MappingPreparationOwner(boot_id='boot',spawn_paused=spawn,ready_probe=lambda *a:True,
        zero_supplier=zero,invalidate_context=lambda ticket:True)
    try:
        owner.prepare(TICKET);owner.cancel();result=owner.close()
        assert result['cleanup_verified'] is True and result['process_group_gone'] is True
        assert owner.snapshot()['state']=='CLOSED' and child.returncode is not None
    finally:
        if child is not None and child.poll() is None:child.terminate();child.wait(timeout=2)


def assembled(tmp_path,initialize=True):
    r,o,now,p,events=make(tmp_path)
    ctx=LocalizationContextAuthority('boot',revoke=lambda old:events.append('revoke'))
    o.invalidate=ctx.invalidate_mapping
    def observe(startup):
        return dict(schema_version=1,change_id=startup['change_id'],boot_id='boot',
            session_id=startup['session_id'],publisher_session=dict(node='/slam_toolbox',
            map_gid='11'*24,tf_gid='22'*24),map_frame='map',base_frame='base_footprint',
            map_revision='ab'*32,map_generated_monotonic_s=now[0],
            tf_generated_monotonic_s=now[0],generated_monotonic_s=now[0],
            departure_pose=[.43,-.2,.1],zero=o.zero(o.ticket))
    c=LocalizationChangeCoordinator(ctx,stop_evidence=o.zero,apply_native=lambda *a:None,
        mode='mapping',prepare_mapping=r.prepare_mapping,observe_mapping=observe,
        mapping_confirmation=r.mapping_confirmation,mapping_admission=r.mapping_admission,
        reserve_mapping=r.reserve_mapping,finish_mapping=r.finish_mapping,clock=lambda:now[0])
    row=c.initialize_mapping(request_id='request') if initialize else None
    return r,o,now,p,events,ctx,c,row


@pytest.mark.parametrize('failure',['cancel','exit','cleanup','receipt'])
def test_fresh_ros_data_cannot_confirm_unusable_original_owner(tmp_path,failure):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    if failure=='cancel':r.cancel_mapping_preparation()
    elif failure=='exit':p.code=1
    elif failure=='cleanup':o.close()
    else:c.calls['request']['native_ack']['session_id']='unowned-session'
    with pytest.raises(AuthorityError):
        c.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
    assert ctx.current()['state']=='FAULT'
    assert c.status('request')['state']=='FAULT'
    assert events.count('spawn')==1


def test_cancel_during_observation_does_not_wait_or_accept_late_data(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    entered=threading.Event();release=threading.Event();errors=[];original=c.observe_mapping
    def observe(startup):
        entered.set();assert release.wait(2);return original(startup)
    def run():
        try:c.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
        except Exception as exc:errors.append(exc)
    c.observe_mapping=observe;worker=threading.Thread(target=run);worker.start();assert entered.wait(1)
    try:
        r.cancel_mapping_preparation()
        assert ctx.current()['state']=='FAULT'
        assert c.status('request')['state']=='VERIFYING'
    finally:release.set();worker.join(2)
    assert not worker.is_alive() and errors
    assert c.status('request')['state']=='FAULT' and ctx.current()['state']=='FAULT'
    o.close();assert o.snapshot()['state']=='CLOSED'


def test_cancel_after_ready_revokes_context_and_cleanup_is_repeatable(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    result=c.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
    identity=result['context']['context_id'];assert ctx.require(identity)
    r.cancel_mapping_preparation()
    with pytest.raises(AuthorityError):ctx.require(identity)
    r.cancel_mapping_preparation();o.close();o.close()
    assert o.snapshot()['state']=='CLOSED' and events.count('finish')==1


def test_cancel_invalidation_failure_retains_child_and_denies_confirmation(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    o.invalidate=lambda ticket:False
    with pytest.raises(AuthorityError,match='INVALIDATION_UNCONFIRMED'):r.cancel_mapping_preparation()
    assert o.snapshot()['state']=='FAULT' and o.process is p
    with pytest.raises(AuthorityError):
        c.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
    assert ctx.current()['state']=='FAULT' and 'finish' not in events


def test_old_owner_cannot_invalidate_newer_epoch(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    c.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
    newer=ctx.begin_change('initial_pose')
    before=ctx.current()
    with pytest.raises(AuthorityError,match='IDENTITY_MISMATCH'):o.cancel()
    assert ctx.current()==before and ctx.pending==newer
    assert o.snapshot()['unresolved']


def test_confirmation_serializes_cleanup_but_cancel_registration_is_immediate(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    entered=threading.Event();release=threading.Event();errors=[]
    original=ctx.verify_mapping
    def verify(*a,**kw):
        entered.set();assert release.wait(2);return original(*a,**kw)
    ctx.verify_mapping=verify
    def confirm():
        try:c.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
        except Exception as exc:errors.append(exc)
    worker=threading.Thread(target=confirm);worker.start();assert entered.wait(1)
    cancelled=threading.Event()
    def cancel():
        try:o.cancel()
        except Exception as exc:errors.append(exc)
        finally:cancelled.set()
    canceller=threading.Thread(target=cancel);canceller.start()
    try:
        assert o.cancel_event.wait(1)
        assert not cancelled.is_set()
    finally:release.set();worker.join(2);canceller.join(2)
    assert not worker.is_alive() and not canceller.is_alive() and not errors
    assert ctx.current()['state']=='FAULT' and cancelled.is_set()


def test_runtime_cancel_does_not_hold_transition_lock_during_invalidation(tmp_path):
    r,o,now,p,events=make(tmp_path)
    entered=threading.Event();release=threading.Event();errors=[];original=o.prepare
    def prepare(ticket):
        value=original(ticket);entered.set();assert release.wait(2);return value
    def invalidate(ticket):
        acquired=r.startup_guard.acquire(blocking=False)
        if acquired:r.startup_guard.release()
        assert acquired, 'authority callback must not run under Runtime transition lock'
        return True
    def run():
        try:r.prepare_mapping(TICKET)
        except Exception as exc:errors.append(exc)
    o.prepare=prepare;o.invalidate=invalidate
    worker=threading.Thread(target=run);worker.start();assert entered.wait(1)
    try:assert r.cancel_startup() is True
    finally:release.set();worker.join(2)
    assert not worker.is_alive() and not errors
    assert o.snapshot()['cancellation_requested'] and not r.switch_active
