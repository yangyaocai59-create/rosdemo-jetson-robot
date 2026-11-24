import copy
from pathlib import Path
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError, digest
from runtime.control_observations import RuntimeControlObservations, STREAM_LIMITS


def setup():
    mono=[10.];wall=[1000.]
    ctx=dict(robot_id='robot',boot_id='boot',service_generation='manager',localization_epoch='epoch',release_id='release',policy_digest='policy')
    store=RuntimeControlObservations(ctx,authority_generation='authority',clock=lambda:mono[0],wall_clock=lambda:wall[0])
    binding=dict(schema_version=1,task_id='task',context_digest=digest(ctx),source_session='source',
        authority_generation='authority',boot_id='boot',fence=1)
    graph={key:f'{i+1:048x}' for i,key in enumerate(('scan','odom','wheels','safety','output','cmd_vel'))}
    values=dict(scan={'valid':True},odom={'valid':True},wheels=[0.,0.,0.,0.],tf={'valid':True,'localization_epoch':'epoch'},
        safety=dict(ready=True,enabled=False,motion_output=True,external_navigation=True,session='session'),
        output=dict(ready=True,authority_generation='authority',boot_id='boot',publisher_endpoint=graph['cmd_vel']))
    def advance(dt):mono[0]+=dt;wall[0]+=dt
    def fresh(except_kind=None):
        store.graph(graph)
        for kind,value in values.items():
            if kind!=except_kind:store.observe(kind,copy.deepcopy(value),generated_monotonic_s=mono[0])
    return store,binding,graph,values,mono,wall,advance,fresh


def test_snapshot_evaluates_all_sources_without_restamping_sensor_age():
    s,b,g,v,m,w,advance,fresh=setup();fresh()
    one=s.inputs(b);advance(.05);s.graph(g)
    two=s.inputs(b)
    assert two['input_seq']>one['input_seq'] and s.snapshot()['source_ages_s']['scan']==pytest.approx(.05)
    assert s.output()['received_monotonic_s']==10.
    advance(.06);s.graph(g)
    with pytest.raises(AuthorityError,match='CONTROL_OUTPUT_STALE'):s.inputs(b)


@pytest.mark.parametrize('kind',tuple(STREAM_LIMITS))
def test_every_stream_is_independently_required_and_expires(kind):
    s,b,g,v,m,w,advance,fresh=setup();fresh(except_kind=kind)
    with pytest.raises(AuthorityError,match='CONTROL_'+kind.upper()+'_STALE'):s.inputs(b)
    s.observe(kind,v[kind],generated_monotonic_s=m[0])
    assert s.inputs(b)['ready']
    advance(STREAM_LIMITS[kind]+.01);fresh(except_kind=kind)
    with pytest.raises(AuthorityError,match='CONTROL_'+kind.upper()+'_STALE'):s.inputs(b)


@pytest.mark.parametrize('bad',('context','boot','generation','schema','fence'))
def test_binding_cannot_claim_another_context_or_authority(bad):
    s,b,g,v,m,w,advance,fresh=setup();fresh()
    b[{'context':'context_digest','boot':'boot_id','generation':'authority_generation','schema':'schema_version','fence':'fence'}[bad]]=True if bad in ('schema','fence') else 'other'
    with pytest.raises((AuthorityError,ValueError)):s.inputs(b)


def test_repeated_source_does_not_refresh_age_and_out_of_order_is_sticky():
    s,b,g,v,m,w,advance,fresh=setup();fresh();advance(.1)
    assert s.observe('scan',v['scan'],generated_monotonic_s=10.) is False
    assert s.snapshot()['source_ages_s']['scan']==pytest.approx(.1)
    with pytest.raises(AuthorityError):s.observe('scan',v['scan'],generated_monotonic_s=9.99)
    with pytest.raises(AuthorityError):s.graph(g)


def test_endpoint_replacement_or_duplicate_graph_cannot_recover_by_healthy_messages():
    s,b,g,v,m,w,advance,fresh=setup();fresh();g['scan']='ff'*24
    with pytest.raises(AuthorityError,match='ENDPOINT_CHANGED'):s.graph(g)
    with pytest.raises(AuthorityError):s.observe('scan',v['scan'],generated_monotonic_s=m[0])


def test_missing_graph_does_not_borrow_sensor_freshness():
    s,b,g,v,m,w,advance,fresh=setup();fresh();advance(.16)
    for kind,value in v.items():s.observe(kind,value,generated_monotonic_s=m[0])
    with pytest.raises(AuthorityError,match='CONTROL_GRAPH_STALE'):s.inputs(b)


@pytest.mark.parametrize('kind',('wall','mono'))
def test_clock_step_is_latched(kind):
    s,b,g,v,m,w,advance,fresh=setup();fresh()
    if kind=='wall':w[0]+=.1
    else:m[0]-=.01;w[0]-=.01
    with pytest.raises(AuthorityError,match='CLOCK_CHANGED'):s.inputs(b)


@pytest.mark.parametrize('bad',('nan','missing','bool','replaced_supervisor','final_endpoint'))
def test_malformed_or_changed_independent_evidence_never_ready(bad):
    s,b,g,v,m,w,advance,fresh=setup();fresh();advance(.01)
    kind='wheels'
    if bad=='nan':v[kind][0]=float('nan')
    elif bad=='missing':v[kind]=[0.]*3
    elif bad=='bool':v[kind][0]=False
    elif bad=='replaced_supervisor':kind='safety';v[kind]['session']='other'
    else:kind='output';v[kind]['publisher_endpoint']='ff'*24
    if bad=='final_endpoint':
        s.observe(kind,v[kind],generated_monotonic_s=m[0])
        with pytest.raises(AuthorityError,match='FINAL_PUBLISHER_CHANGED'):s.output()
    else:
        with pytest.raises((ValueError,AuthorityError)):s.observe(kind,v[kind],generated_monotonic_s=m[0])
        with pytest.raises(AuthorityError):s.inputs(b)


def test_native_wall_stamp_and_wheel_stop_need_fresh_continuous_distinct_samples():
    s,b,g,v,m,w,advance,fresh=setup();fresh(except_kind='wheels')
    s.observe('wheels',[0.]*4,source_timestamp_ns=round(w[0]*1e9))
    assert not s.wheel_stop(10.)['stopped_verified']
    for _ in range(6):
        advance(.1);s.observe('wheels',[0.]*4,source_timestamp_ns=round(w[0]*1e9))
    assert s.wheel_stop(10.)['stopped_verified']
    proof=s.wheel_stop(10.)
    assert len(proof['samples'])==7
    advance(.1);s.observe('wheels',[.01,0.,0.,0.],source_timestamp_ns=round(w[0]*1e9))
    assert not s.wheel_stop(10.)['stopped_verified']
    assert not s.wheel_stop(m[0])['stopped_verified']


def test_future_and_stale_native_timestamp_never_become_recent_on_receipt():
    for delta in (1.,-.5):
        s,b,g,v,m,w,advance,fresh=setup();fresh()
        with pytest.raises(AuthorityError):s.observe('scan',v['scan'],source_timestamp_ns=round((w[0]+delta)*1e9))


def test_same_native_nanosecond_stamp_is_not_two_samples_after_rounding():
    s,b,g,v,m,w,advance,fresh=setup()
    stamp=round(w[0]*1e9)
    assert s.observe('wheels',[0.]*4,source_timestamp_ns=stamp)
    advance(.001)
    assert s.observe('wheels',[0.]*4,source_timestamp_ns=stamp) is False
    assert len(s.wheels)==1


@pytest.mark.parametrize('kind', ['scan','odom','tf'])
@pytest.mark.parametrize('bad', [1,1.0])
def test_numeric_one_is_not_sensor_validity(kind,bad):
    s,b,g,v,m,w,advance,fresh=setup()
    v[kind]['valid']=bad
    with pytest.raises((AuthorityError,ValueError)):
        s.observe(kind,v[kind],generated_monotonic_s=m[0])
    with pytest.raises(AuthorityError):s.graph(g)
