import copy
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from runtime.mapping_zero import MappingZeroCollector
from runtime.control_observations import RuntimeControlObservations


def setup():
    now=[10.];wall=[1000.]
    context=dict(robot_id='robot',boot_id='boot',service_generation='manager',
        localization_epoch='preparation-only',release_id='release',policy_digest='policy')
    store=RuntimeControlObservations(context,authority_generation='authority',clock=lambda:now[0],wall_clock=lambda:wall[0])
    graph={k:f'{n+1:048x}' for n,k in enumerate(('scan','odom','wheels','safety','output','cmd_vel'))}
    for i in range(7):
        now[0]=10.+i*.1;wall[0]=1000.+i*.1
        store.observe('wheels',[0.]*4,generated_monotonic_s=now[0])
    def fresh(sequence=1,velocity=None):
        store.graph(graph)
        store.observe('output',dict(ready=True,boot_id='boot',authority_generation='authority',
            publisher_endpoint=graph['cmd_vel']),generated_monotonic_s=now[0])
        store.observe_publication(dict(schema_version=1,sequence=sequence,generated_monotonic_s=now[0],
            velocity=[0.]*6 if velocity is None else velocity))
    fresh()
    authority=dict(schema_version=1,boot_id='boot',authority_generation='authority',state='IDLE',
        sampled_monotonic_s=now[0],revision=1,context_digest=None,source_session=None,command=None)
    producer=dict(schema_version=1,change_id='change',boot_id='boot',authority_generation='authority',
        generated_monotonic_s=now[0],quiescent=True)
    collector=MappingZeroCollector(store,authority_snapshot=lambda:copy.deepcopy(authority),
        producer_snapshot=lambda change:copy.deepcopy(producer),boot_id='boot',authority_generation='authority',clock=lambda:now[0])
    return collector,store,now,wall,authority,producer,fresh


def collect(c):return c.collect({'change_id':'change'},since=10.)

def test_collects_actual_zero_and_half_second_wheels_without_requiring_existing_map():
    c,s,n,w,a,p,f=setup();value=collect(c)
    assert value['final_output_zero'] is True and value['nonzero_authorized'] is False
    assert value['stopped_verified'] is True
    assert set(s.values)=={'output','wheels'}  # No fabricated scan/TF readiness.


@pytest.mark.parametrize('state',['ACTIVE','RESERVED','BOOT_LOCKED','DRAINING','FAULT_LOCKED'])
def test_other_owner_or_unreconciled_authority_refuses(state):
    c,s,n,w,a,p,f=setup();a['state']=state
    with pytest.raises(AuthorityError,match='NOT_IDLE'):collect(c)


@pytest.mark.parametrize('bad',['missing','nonzero','expired','replay','bool','future'])
def test_output_heartbeat_cannot_stand_in_for_fresh_zero_publication(bad):
    c,s,n,w,a,p,f=setup()
    if bad=='missing':s.observe_publication(None)
    elif bad=='expired':
        n[0]+=.11;w[0]+=.11;s.graph(s.endpoints)
        s.observe('output',s.values['output']['value'],generated_monotonic_s=n[0])
    else:
        value=copy.deepcopy(s.publication)
        if bad=='nonzero':n[0]+=.01;w[0]+=.01;value.update(sequence=2,generated_monotonic_s=n[0],velocity=[.1,0,0,0,0,0])
        elif bad=='replay':value['velocity'][0]=.1
        elif bad=='bool':value['sequence']=True
        else:value['generated_monotonic_s']=n[0]+1
        if bad!='nonzero':
            with pytest.raises((ValueError,AuthorityError)):s.observe_publication(value)
        else:s.observe_publication(value)
    with pytest.raises(AuthorityError):collect(c)


def test_null_receipt_does_not_reset_replay_history_or_resurrect_old_sample():
    c,s,n,w,a,p,f=setup();old=copy.deepcopy(s.publication)
    s.observe_publication(None);s.observe_publication(old)
    with pytest.raises(AuthorityError,match='PUBLICATION_STALE'):s.output_publication()
    old['sequence']=0
    with pytest.raises(ValueError):s.observe_publication(old)


@pytest.mark.parametrize('what',['authority','producer','wheels','output','slow'])
def test_changes_during_owner_collection_never_produce_fresh_zero_receipt(what):
    c,s,n,w,a,p,f=setup()
    def producer(change):
        if what=='authority':a['revision']+=1
        elif what=='producer':p['quiescent']=False
        elif what=='slow':n[0]+=.3;w[0]+=.3
        else:
            n[0]+=.01;w[0]+=.01
            if what=='wheels':s.observe('wheels',[.1,0,0,0],generated_monotonic_s=n[0])
            else:f(2,[.1,0,0,0,0,0])
        return copy.deepcopy(p)
    c.producer_snapshot=producer
    if what=='wheels':assert collect(c)['stopped_verified'] is False
    else:
        with pytest.raises(AuthorityError):collect(c)


@pytest.mark.parametrize('field,bad',[('change_id','other'),('boot_id','old'),('authority_generation','old'),
    ('quiescent',1),('generated_monotonic_s',9.),('schema_version',True)])
def test_producer_owner_evidence_is_independent_fresh_and_strict(field,bad):
    c,s,n,w,a,p,f=setup();p[field]=bad
    with pytest.raises((AuthorityError,ValueError)):collect(c)
