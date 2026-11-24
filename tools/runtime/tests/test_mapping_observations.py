"""Collector failure boundaries with fake native messages, no ROS startup."""
import copy
from pathlib import Path
import sys
import threading
from types import SimpleNamespace as N

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.authority_protocol import AuthorityError
from framework.mapping_bootstrap import mapping_observation
from runtime.mapping_observations import RosMappingBootstrapObserver


def fixture(monkeypatch):
    observer=RosMappingBootstrapObserver.__new__(RosMappingBootstrapObserver)
    mono=[10.];wall=[1000.]
    observer.clock=lambda:mono[0];observer.wall_clock=lambda:wall[0]
    observer.born=observer.last_now=10.;observer.offset=990.
    observer.lock=threading.RLock();observer.closed=False;observer.error=None
    observer.record=observer.session_endpoints=None
    observer.session='session';observer.boot_id='boot'
    pubs=dict(node='/slam_toolbox',map_gid='11'*24,tf_gid='22'*24)
    observer._publishers=lambda:copy.deepcopy(pubs)
    monkeypatch.setitem(sys.modules,'rclpy.serialization',N(serialize_message=lambda msg:repr(msg).encode()))
    monkeypatch.setitem(sys.modules,'rclpy.time',N(Time=lambda:None))
    q=N(x=0.,y=0.,z=0.,w=1.);position=N(x=.43,y=-.2,z=0.)
    stamp=N(sec=1000,nanosec=0)
    transform=N(header=N(stamp=stamp),transform=N(translation=position,rotation=q))
    observer.buffer=N(lookup_transform=lambda *a:transform)
    observer.zero_supplier=lambda change:dict(schema_version=1,change_id=change,boot_id='boot',
        authority_generation='authority',generated_monotonic_s=mono[0],final_output_zero=True,
        nonzero_authorized=False,stopped_verified=True,producer_quiescent=True)
    grid=N(header=N(stamp=stamp,frame_id='map'),info=N(width=2,height=2,resolution=.05,
        origin=N(position=N(x=0.,y=0.,z=0.),orientation=q)),data=[0,0,0,100])
    startup=dict(schema_version=1,change_id='change',boot_id='boot',session_id='session',
        started_monotonic_s=10.,zero_only=True)
    return observer,grid,startup,mono,wall,pubs


def test_native_source_time_not_receipt_time_and_historical_map_is_ignored(monkeypatch):
    o,g,s,m,w,p=fixture(monkeypatch)
    old=copy.deepcopy(g);old.header.stamp.sec-=1;o._map(old)
    assert o.record is None and o.error is None
    o._map(g);m[0]+=.1;w[0]+=.1
    observed=o.observe(s)
    assert observed['map_generated_monotonic_s']==10.
    assert observed['tf_generated_monotonic_s']==10.
    assert observed['generated_monotonic_s']==10.1
    assert observed['departure_pose']==[.43,-.2,0.]
    assert mapping_observation(observed,s,{'change_id':'change'},'boot','authority',m[0])==observed
    m[0]+=2.;w[0]+=2.
    # A newer evaluation does not make old map/TF fresh.
    with pytest.raises(AuthorityError,match='STALE'):
        mapping_observation(o.observe(s),s,{'change_id':'change'},'boot','authority',m[0])


@pytest.mark.parametrize('bad',['source_regression','same_stamp_changed','publisher','wall','monotonic','malformed'])
def test_contradictory_native_observation_latches_and_cannot_recover(bad,monkeypatch):
    o,g,s,m,w,p=fixture(monkeypatch);o._map(g)
    if bad=='source_regression':
        m[0]+=.1;w[0]+=.1;g.header.stamp.nanosec=100000000;o._map(g)
        g.header.stamp.nanosec=50000000
    elif bad=='same_stamp_changed':g.data[0]=100
    elif bad=='publisher':p['map_gid']='33'*24
    elif bad=='wall':w[0]+=.2
    elif bad=='monotonic':m[0]-=.1;w[0]-=.1
    else:g.info.width=3
    o._map(g)
    assert o.error
    with pytest.raises(AuthorityError):o.observe(s)
    with pytest.raises(AuthorityError):o.observe(s)


def test_duplicate_map_does_not_update_source_age(monkeypatch):
    o,g,s,m,w,p=fixture(monkeypatch);o._map(g);first=copy.deepcopy(o.record)
    m[0]+=.1;w[0]+=.1;o._map(g)
    assert o.record==first


def test_closed_observer_and_replaced_session_cannot_supply_context(monkeypatch):
    o,g,s,m,w,p=fixture(monkeypatch);o._map(g)
    with pytest.raises(AuthorityError,match='SESSION_CHANGED'):o.observe(dict(s,session_id='other'))
    o.closed=True
    with pytest.raises(AuthorityError,match='CLOSED'):o.observe(s)


def test_native_tf_set_change_latches_and_preserves_first_diagnostic(monkeypatch):
    o,g,s,m,w,p=fixture(monkeypatch)
    p.pop('tf_gid');p['tf_gids']=['22'*24,'33'*24]
    o._map(g)
    assert o.observe(s)['publisher_session']['tf_gids']==['22'*24,'33'*24]
    p['tf_gids']=['22'*24,'44'*24]
    o._map(g)
    assert o.error=='MAPPING_PUBLISHERS_CHANGED'
    detail=copy.deepcopy(o.error_detail)
    o._map(g)
    assert o.error_detail==detail
    with pytest.raises(AuthorityError):o.observe(s)
