"""Repeated zero-only mapping sessions, using the original Runtime/coordinator."""
import copy
import json
import threading

import pytest

from test_mapping_preparation import assembled,Child
from framework.authority_protocol import AuthorityError
from runtime.mapping_preparation import MappingPreparationOwner
import runtime.manager as runtime_module


def replacement(owner,ctx):
    child=Child();child.pid+=1
    def finish(process):
        child.code=0
        return dict(created=True,cleanup_verified=True,leader_exited=True,process_group_gone=True)
    return MappingPreparationOwner(boot_id=owner.boot_id,spawn_paused=lambda session:child,
        ready_probe=lambda *a:True,zero_supplier=owner.zero,invalidate_context=ctx.invalidate_mapping,
        finish=finish,clock=owner.clock)


def confirm(c,row):
    return c.confirm_mapping(row['request_id'],row['ticket']['change_id'],alignment_confirmed=True)


def retire(c,row):return c.retire_mapping(row['request_id'],row['ticket']['change_id'])


def test_two_complete_sessions_keep_old_requests_and_durable_cleanup(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);first=confirm(c,row)
    with pytest.raises(AuthorityError,match='NOT_RETIRED'):c.initialize_mapping(request_id='too-early')
    closed=retire(c,row)
    assert closed['state']=='RETIRED' and ctx.current()['state']=='INVALID'
    assert retire(c,row)==closed and c.initialize_mapping(request_id='request')==closed
    assert events.count('spawn')==1 and events.count('finish')==1
    before=ctx.current()
    with pytest.raises(AuthorityError,match='FRESH_OWNER_REQUIRED'):c.initialize_mapping(request_id='second')
    assert ctx.current()==before and c.active is None and 'second' not in c.calls
    new=replacement(o,ctx);r.replace_mapping_preparation(new,previous_ticket=row['ticket'])
    second=c.initialize_mapping(request_id='second')
    previous_observe=c.observe_mapping
    def observe(startup):
        value=previous_observe(startup)
        value['zero']=new.zero(new.ticket)
        value['publisher_session'].update(map_gid='33'*24,tf_gid='44'*24)
        return value
    c.observe_mapping=observe
    current=confirm(c,second)
    assert current['context']['mapping_session_id']!=first['context']['mapping_session_id']
    assert current['context']['epoch_seq']>first['context']['epoch_seq']
    assert retire(c,row)==closed  # Old request never cleans the new process.
    assert new.snapshot()['state']=='PREPARED'
    with pytest.raises(AuthorityError):ctx.require(first['context']['context_id'])
    retire(c,second)
    records=[json.loads(path.read_text()) for path in r.root.glob('mapping_retirement_*.json')]
    assert len(records)==2 and all(item['state']=='RETIRED' for item in records)
    assert {item['receipt']['ticket']['change_id'] for item in records}=={row['ticket']['change_id'],second['ticket']['change_id']}


def test_closed_process_alone_does_not_allow_replacement_or_new_mode(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);o.close()
    assert r.status()['mapping_handoff_pending'] is True
    with pytest.raises(AuthorityError,match='NOT_RETIRED'):
        r.replace_mapping_preparation(replacement(o,ctx),previous_ticket=row['ticket'])
    with pytest.raises(RuntimeError,match='交接'):r.switch('search')
    retire(c,row)
    assert r.status()['mapping_handoff_pending'] is False


@pytest.mark.parametrize('stage',['CLEANED','RETIRED'])
def test_durability_failure_retains_owner_and_can_retry_without_respawn(tmp_path,monkeypatch,stage):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    original=runtime_module.write_json;failed=[]
    def write(path,value):
        if value['state']==stage and not failed:
            failed.append(True);raise OSError('simulated fsync failure')
        return original(path,value)
    monkeypatch.setattr(runtime_module,'write_json',write)
    with pytest.raises(OSError):retire(c,row)
    assert r.mapping_retirement is None and r.mapping_preparation is o
    assert c.status('request')['state']=='FAULT'
    with pytest.raises(AuthorityError):r.replace_mapping_preparation(replacement(o,ctx),previous_ticket=row['ticket'])
    assert retire(c,row)['state']=='RETIRED'
    assert events.count('spawn')==1 and events.count('finish')==1
    final=c.status('request')
    assert final['retirement_attempts']==2 and final['first_retirement_failure']=='MAPPING_RETIREMENT_FAILED'


@pytest.mark.parametrize('failure',['group','zero','invalidation'])
def test_uncertain_cleanup_never_releases_context_or_owner(tmp_path,failure):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    if failure=='group':o.finish=lambda p:dict(created=True,cleanup_verified=False,leader_exited=True,process_group_gone=False)
    elif failure=='zero':
        original=o.zero;o.zero=lambda ticket:dict(original(ticket),stopped_verified=False)
    else:o.invalidate=lambda ticket:False
    with pytest.raises(AuthorityError):retire(c,row)
    assert r.mapping_retirement is None and ctx.pending==row['ticket']
    assert not list(r.root.glob('mapping_retirement_*.json'))
    with pytest.raises(AuthorityError):r.replace_mapping_preparation(replacement(o,ctx),previous_ticket=row['ticket'])


@pytest.mark.parametrize('failure',['same','cancelled','boot','old_ticket'])
def test_invalid_replacement_rejected(tmp_path,failure):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);retire(c,row)
    new=o if failure=='same' else replacement(o,ctx)
    if failure=='cancelled':new.cancel()
    if failure=='boot':new.boot_id='other-boot'
    ticket=dict(row['ticket'],change_id='wrong') if failure=='old_ticket' else row['ticket']
    with pytest.raises(AuthorityError):r.replace_mapping_preparation(new,previous_ticket=ticket)
    assert r.mapping_preparation is o


def test_retirement_allows_status_but_blocks_new_work_and_replacement(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path)
    entered=threading.Event();release=threading.Event();errors=[];original=o.finish
    def finish(process):entered.set();assert release.wait(2);return original(process)
    o.finish=finish
    def run():
        try:retire(c,row)
        except BaseException as exc:errors.append(exc)
    worker=threading.Thread(target=run);worker.start();assert entered.wait(1)
    try:
        assert c.status('request')['state']=='RETIRING'
        assert r.status()['mapping_preparation']['state']=='CLEANING'
        with pytest.raises(AuthorityError,match='BUSY'):retire(c,row)
        with pytest.raises(AuthorityError):c.initialize_mapping(request_id='second')
        with pytest.raises(AuthorityError):r.replace_mapping_preparation(replacement(o,ctx),previous_ticket=row['ticket'])
        with pytest.raises(RuntimeError):r.switch('standby')
    finally:release.set();worker.join(2)
    assert not worker.is_alive() and not errors and c.status('request')['state']=='RETIRED'


def test_closed_coordinator_still_allows_cleanup_but_never_new_work(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);c.close()
    assert retire(c,row)['state']=='RETIRED'
    with pytest.raises(AuthorityError,match='CLOSED'):c.initialize_mapping(request_id='second')


@pytest.mark.parametrize('field,value',[('boot_id','other'),('state','PREPARED'),('session_id',''),('session_id','other-session'),
    ('cleanup',dict(created=False,cleanup_verified=True)),
    ('cleanup',dict(created=True,cleanup_verified=True,leader_exited=True,process_group_gone=False))])
def test_context_rejects_incorrect_private_cleanup_evidence(tmp_path,field,value):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);o.close()
    receipt=dict(schema_version=1,boot_id='boot',ticket=row['ticket'],session_id=o.session,state='CLOSED',cleanup=o.cleanup)
    receipt[field]=value
    with pytest.raises((AuthorityError,ValueError)):ctx.retire_mapping(row['ticket'],receipt)
    assert ctx.pending==row['ticket']


def test_revoke_failure_blocks_retirement_until_explicit_successful_retry(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);confirm(c,row)
    original=ctx.revoke
    def fail(previous):raise OSError('revocation transport unavailable')
    ctx.revoke=fail
    with pytest.raises(OSError):retire(c,row)
    assert ctx.current()['reason_code']=='AUTHORITY_REVOKE_UNCONFIRMED'
    assert 'finish' not in events and r.mapping_retirement is None
    ctx.revoke=original
    assert retire(c,row)['state']=='RETIRED'


def test_cleanup_ticket_boolean_epoch_is_not_an_integer_receipt(tmp_path):
    r,o,now,p,events,ctx,c,row=assembled(tmp_path);o.close()
    receipt=dict(schema_version=1,boot_id='boot',ticket=dict(row['ticket'],epoch_seq=True),
        session_id=o.session,state='CLOSED',cleanup=o.cleanup)
    with pytest.raises(ValueError):ctx.retire_mapping(row['ticket'],receipt)
    assert ctx.pending==row['ticket']


@pytest.mark.parametrize('failure',['stop','cancel','closed','malformed','timeout'])
def test_pre_spawn_failure_has_registered_no_child_cleanup(tmp_path,failure):
    r,o,now,p,events,ctx,c,_=assembled(tmp_path,initialize=False)
    original=c.stop_evidence;c.stop_timeout=.02
    def observe(ticket):
        value=original(ticket)
        assert o.snapshot()['state']=='RESERVED' and o.snapshot()['ticket']==ticket
        if failure=='stop':value['stopped_verified']=False
        elif failure=='cancel':o.cancel()
        elif failure=='closed':c.close()
        elif failure=='malformed':value['schema_version']=2
        else:now[0]+=.1
        return value
    c.stop_evidence=observe
    with pytest.raises((AuthorityError,ValueError)):c.initialize_mapping(request_id='request')
    row=c.status('request');original_reason=row['reason_code']
    assert row['state']=='FAULT' and row['preparation_reserved'] is True
    assert 'spawn' not in events and o.snapshot()['spawn_attempted'] is False
    # Owner's independent zero supplier now proves the safe stopped condition.
    result=retire(c,row)
    assert result['state']=='RETIRED' and result['cleanup']['cleanup']['created'] is False
    assert result['pre_retirement_state']=='FAULT' and result['pre_retirement_reason_code']==original_reason
    assert ctx.current()['state']=='INVALID' and events.count('finish')==1
    assert 'spawn' not in events


def test_pre_spawn_cleanup_still_requires_fresh_independent_stop(tmp_path):
    r,o,now,p,events,ctx,c,_=assembled(tmp_path,initialize=False)
    original=o.zero
    o.zero=lambda ticket:dict(original(ticket),final_output_zero=False)
    c.stop_evidence=o.zero
    with pytest.raises(AuthorityError):c.initialize_mapping(request_id='request')
    row=c.status('request')
    with pytest.raises(AuthorityError):retire(c,row)
    assert 'spawn' not in events and 'finish' not in events and r.mapping_retirement is None
    o.zero=original
    assert retire(c,row)['state']=='RETIRED'


def test_unknown_spawn_must_not_use_no_child_retirement(tmp_path):
    r,o,now,p,events,ctx,c,_=assembled(tmp_path,initialize=False)
    def spawn(session):raise OSError('unknown partial spawn')
    o.spawn=spawn
    with pytest.raises(OSError):c.initialize_mapping(request_id='request')
    with pytest.raises(AuthorityError,match='SPAWN_UNCERTAIN'):retire(c,c.status('request'))
    assert r.mapping_retirement is None and ctx.pending is not None and 'finish' not in events


def test_generic_startup_cancel_during_reserved_input_wait_prevents_spawn(tmp_path):
    r,o,now,p,events,ctx,c,_=assembled(tmp_path,initialize=False)
    entered=threading.Event();release=threading.Event();errors=[];original=c.stop_evidence
    def observe(ticket):
        entered.set();assert release.wait(2);return original(ticket)
    def run():
        try:c.initialize_mapping(request_id='request')
        except Exception as exc:errors.append(exc)
    c.stop_evidence=observe;worker=threading.Thread(target=run);worker.start();assert entered.wait(1)
    try:
        assert not r.switch_active and o.snapshot()['state']=='RESERVED'
        assert r.cancel_startup() is True
        assert o.cancel_event.is_set()
    finally:release.set();worker.join(2)
    assert not worker.is_alive() and errors and 'spawn' not in events
    row=c.status('request')
    assert row['reason_code']=='MAPPING_PREPARATION_CANCELLED'
    assert retire(c,row)['state']=='RETIRED'
    assert r.cancel_startup() is False
