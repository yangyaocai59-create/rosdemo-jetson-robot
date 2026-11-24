"""Fresh-map bootstrap through the existing context coordinator, no devices."""
import copy
from contextlib import nullcontext
from pathlib import Path
import sys
import threading

import pytest

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'src/rosdemo_localization_context'))
from framework.authority_protocol import AuthorityError
from framework.localization_epoch import LocalizationContextAuthority
from rosdemo_localization_context.coordinator import LocalizationChangeCoordinator


def make():
    now=[10.];events=[];sessions={}
    ctx=LocalizationContextAuthority('boot',revoke=lambda old:events.append('revoke'))
    def zero(ticket):
        events.append('zero')
        return dict(schema_version=1,change_id=ticket['change_id'],boot_id='boot',
            authority_generation='motion-authority',generated_monotonic_s=now[0],
            final_output_zero=True,nonzero_authorized=False,
            stopped_verified=True,producer_quiescent=True)
    def prepare(ticket):
        assert ctx.current()['state']=='APPLYING'
        events.append('prepare-paused')
        sessions[ticket['change_id']]='new-mapping-session'
        return dict(schema_version=1,change_id=ticket['change_id'],boot_id='boot',
            session_id='new-mapping-session',started_monotonic_s=now[0],zero_only=True)
    def observe(startup):
        events.append('observe')
        return dict(schema_version=1,change_id=startup['change_id'],boot_id='boot',
            session_id=startup['session_id'],publisher_session=dict(node='/slam_toolbox',
            map_gid='11'*24,tf_gid='22'*24),map_frame='map',base_frame='base_footprint',
            map_revision='ab'*32,map_generated_monotonic_s=now[0],
            tf_generated_monotonic_s=now[0],generated_monotonic_s=now[0],
            departure_pose=[.43,-.2,.1],zero=zero({'change_id':startup['change_id']}))
    def finish(ticket,commit):
        ctx.invalidate_mapping(ticket)
        receipt=dict(schema_version=1,boot_id='boot',ticket=ticket,
            session_id=sessions[ticket['change_id']],state='CLOSED',
            cleanup=dict(created=True,cleanup_verified=True,leader_exited=True,process_group_gone=True))
        commit(receipt);return receipt
    gate=LocalizationChangeCoordinator(ctx,stop_evidence=zero,
        apply_native=lambda *a:pytest.fail('fresh map must not use saved-map native load'),
        mode='mapping',clock=lambda:now[0],prepare_mapping=prepare,observe_mapping=observe,
        mapping_confirmation=lambda startup:nullcontext(),mapping_admission=lambda:True,
        reserve_mapping=lambda ticket:True,finish_mapping=finish)  # Pure context tests; real owner tested separately.
    return ctx,gate,now,events


def confirm(gate,row):
    return gate.confirm_mapping(row['request_id'],row['ticket']['change_id'],alignment_confirmed=True)


def test_new_mapping_has_live_identity_and_measured_departure_without_saved_map():
    ctx,g,now,events=make()
    row=g.initialize_mapping(request_id='request')
    assert events==['revoke','zero','prepare-paused','zero']
    assert row['state']=='VERIFYING' and ctx.current()['state']=='VERIFYING'
    assert g.initialize_mapping(request_id='request')==row
    value=confirm(g,row)['context']
    assert value['schema_version']==2 and value['map_bundle_digest'] is None
    assert value['map_identity_kind']=='live_mapping_session'
    assert value['mapping_session_id']=='new-mapping-session'
    assert value['departure_pose']==[.43,-.2,.1]  # Never replaced by (0,0,0).
    assert value['load_ack_verified'] is False and value['mode']=='mapping'
    assert 'motion_authorized' not in value
    before=value['context_id'];ctx.observe_map_revision('cd'*32)
    assert ctx.require(before)['map_revision']=='cd'*32
    value['departure_pose'][0]=99
    assert ctx.require(before)['departure_pose'][0]==.43


def test_public_native_execute_cannot_enter_mapping_initialization():
    ctx,g,now,events=make()
    with pytest.raises(ValueError):g.execute('initialize_mapping',{})
    assert not events and ctx.current()['state']=='INVALID'


def test_missing_mapping_ports_never_fall_back_to_legacy_launch():
    ctx,g,now,events=make();g.prepare_mapping=None
    with pytest.raises(AuthorityError,match='UNAVAILABLE'):g.initialize_mapping(request_id='request')
    assert not events


@pytest.mark.parametrize('field,bad',[
    ('final_output_zero',False),('nonzero_authorized',True),('stopped_verified',1),
    ('producer_quiescent',1),('boot_id','other'),('change_id','old'),
    ('generated_monotonic_s',9.),('schema_version',True)])
def test_no_zero_preparation_without_independent_stop_and_output_facts(field,bad):
    ctx,g,now,events=make();original=g.stop_evidence
    def stop(ticket):
        value=original(ticket);value[field]=bad;return value
    g.stop_evidence=stop;g.stop_timeout=.02
    with pytest.raises((AuthorityError,ValueError)):g.initialize_mapping(request_id='request')
    assert 'prepare-paused' not in events
    assert ctx.current()['state']=='FAULT'
    assert g.initialize_mapping(request_id='request')['state']=='FAULT'
    with pytest.raises(AuthorityError):g.initialize_mapping(request_id='another')


@pytest.mark.parametrize('after_start',[False,True])
def test_slow_start_or_late_post_start_observation_stays_fault(after_start):
    ctx,g,now,events=make();g.mapping_start_timeout=.1
    if after_start:
        original=g.stop_evidence
        def slow(ticket):
            if 'prepare-paused' in events:now[0]+=.11
            return original(ticket)
        g.stop_evidence=slow
    else:
        original=g.prepare_mapping
        def slow(ticket):
            value=original(ticket);now[0]+=.11;return value
        g.prepare_mapping=slow
    with pytest.raises(AuthorityError,match='TIMEOUT_OR_CLOCK'):g.initialize_mapping(request_id='request')
    assert events.count('prepare-paused')==1
    assert g.initialize_mapping(request_id='request')['state']=='FAULT'
    assert ctx.current()['state']=='FAULT'


def test_old_saved_map_confirmation_cannot_bypass_new_mapping_evidence():
    ctx,g,now,events=make();row=g.initialize_mapping(request_id='request')
    with pytest.raises(AuthorityError,match='LIVE_EVIDENCE'):
        g.confirm('request',row['ticket']['change_id'],map_bundle_digest='old-map',
            publisher_session={'gid':'old'},tf_fresh=True,alignment_confirmed=True)
    assert ctx.current()['state']=='VERIFYING'
    with pytest.raises(AuthorityError):g.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=1)
    assert 'observe' not in events


@pytest.mark.parametrize('mutate',[
    lambda v:v.update(session_id='old'),lambda v:v.update(change_id='old'),
    lambda v:v.update(boot_id='old'),lambda v:v.update(map_generated_monotonic_s=9.),
    lambda v:v.update(tf_generated_monotonic_s=9.),lambda v:v.update(generated_monotonic_s=9.),
    lambda v:v.update(map_frame='odom'),lambda v:v.update(base_frame='base_link'),
    lambda v:v.update(departure_pose=[True,0,0]),lambda v:v.update(departure_pose=[float('nan'),0,0]),
    lambda v:v['publisher_session'].update(map_gid='00'*24),
    lambda v:v['zero'].update(nonzero_authorized=True),
    lambda v:v['zero'].update(authority_generation='replacement'),
    lambda v:v.update(map_bundle_digest='pretend-disk-hash')])
def test_changed_stale_or_malformed_mapping_observation_cannot_confirm(mutate):
    ctx,g,now,events=make();row=g.initialize_mapping(request_id='request');original=g.observe_mapping
    def changed(startup):
        value=original(startup);mutate(value);return value
    g.observe_mapping=changed
    with pytest.raises((AuthorityError,ValueError)):confirm(g,row)
    assert ctx.current()['state']=='FAULT' and g.status('request')['state']=='FAULT'


@pytest.mark.parametrize('same', ['map_gid','tf_gid','mapping_session_id'])
def test_restart_new_map_cannot_reuse_previous_session_or_endpoints(same):
    ctx,g,now,events=make();first=g.initialize_mapping(request_id='first');value=confirm(g,first)['context']
    g.retire_mapping('first',first['ticket']['change_id'])
    original=g.prepare_mapping
    def start(ticket):
        result=original(ticket)
        if same!='mapping_session_id':result['session_id']='second-session'
        return result
    g.prepare_mapping=start;original_observer=g.observe_mapping
    def observe(startup):
        result=original_observer(startup)
        result['publisher_session'].update(map_gid='33'*24,tf_gid='44'*24)
        if same in ('map_gid','tf_gid'):result['publisher_session'][same]=value['publisher_session'][same]
        return result
    g.observe_mapping=observe;second=g.initialize_mapping(request_id='second')
    with pytest.raises(AuthorityError,match='PREVIOUS_SESSION_REUSED'):confirm(g,second)
    with pytest.raises(AuthorityError):ctx.require(value['context_id'])


@pytest.mark.parametrize('reused', ['11'*24, '22'*24, '55'*24])
def test_new_mapping_rejects_reuse_of_any_previous_endpoint_including_auxiliary_tf(reused):
    ctx,g,now,events=make();observe=g.observe_mapping
    def first(startup):
        result=observe(startup)
        result['publisher_session']=dict(node='/slam_toolbox',map_gid='11'*24,tf_gids=['22'*24,'55'*24])
        return result
    g.observe_mapping=first
    row=g.initialize_mapping(request_id='first');confirm(g,row)
    g.retire_mapping('first',row['ticket']['change_id'])
    prepare=g.prepare_mapping
    g.prepare_mapping=lambda ticket:dict(prepare(ticket),session_id='second-session')
    def second(startup):
        result=observe(startup)
        result['publisher_session']=dict(node='/slam_toolbox',map_gid='33'*24,tf_gids=sorted([reused,'44'*24]))
        return result
    g.observe_mapping=second;row=g.initialize_mapping(request_id='second')
    with pytest.raises(AuthorityError,match='PREVIOUS_SESSION_REUSED'):confirm(g,row)


def test_close_while_observing_cannot_promote_context_and_does_not_block():
    ctx,g,now,events=make();row=g.initialize_mapping(request_id='request')
    entered=threading.Event();release=threading.Event();errors=[];original=g.observe_mapping
    def observer(startup):
        entered.set();assert release.wait(2);return original(startup)
    def run():
        try:confirm(g,row)
        except Exception as exc:errors.append(exc)
    g.observe_mapping=observer;thread=threading.Thread(target=run);thread.start();assert entered.wait(1)
    try:
        g.close()
        assert g.status('request')['state']=='VERIFYING'
    finally:release.set();thread.join(2)
    assert not thread.is_alive() and errors
    assert ctx.current()['state']!='READY'
