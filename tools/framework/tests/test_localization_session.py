"""No ROS graph: exercise discovery replacements with fake endpoint records."""
import sys
from pathlib import Path
from types import SimpleNamespace as S

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.localization_session import (LocalizationSessionError,
    LocalizationSessionGuard, read_publisher_session)


def endpoint(value, kind, **changes):
    values=dict(node_name='slam_toolbox',node_namespace='/',topic_type=kind,
                endpoint_gid=[value]*24)
    values.update(changes)
    return S(**values)


class Graph:
    def __init__(self):
        self.maps=[endpoint(1,'nav_msgs/msg/OccupancyGrid')]
        self.transforms=[endpoint(2,'tf2_msgs/msg/TFMessage'),
                         endpoint(3,'tf2_msgs/msg/TFMessage',node_name='rosdemo_ekf')]
        self.now=10.
        self.calls=[]
        self.guard=LocalizationSessionGuard(self.publishers,clock=lambda:self.now)

    def publishers(self,topic):
        self.calls.append(topic)
        return self.maps if topic=='/map' else self.transforms


def test_same_publishers_bind_once_with_explicit_evidence_scope():
    g=Graph();expected=g.guard.bind();g.guard.check(force=True)
    assert expected.node=='/slam_toolbox' and expected.map_gid=='01'*24
    evidence=g.guard.report()
    assert not evidence['invalidated'] and evidence['scope']=='observed_dds_publisher_endpoints'
    assert not evidence['live_map_contents_verified'] and not evidence['in_place_relocalization_detected']
    assert not evidence['discovery_is_liveness_proof']
    with pytest.raises(LocalizationSessionError,match='rebound'):g.guard.bind()


@pytest.mark.parametrize('which',['map','tf'])
def test_restart_same_name_different_gid_invalidates_old_task_permanently(which):
    g=Graph();g.guard.bind()
    record=g.maps[0] if which=='map' else g.transforms[0]
    old=list(record.endpoint_gid);record.endpoint_gid=[9]*24
    with pytest.raises(LocalizationSessionError,match='replaced'):g.guard.check(force=True)
    record.endpoint_gid=old
    with pytest.raises(LocalizationSessionError):g.guard.check(force=True)
    assert g.guard.report()['invalidated']


def test_periodic_discovery_is_throttled_but_before_goal_force_is_not():
    g=Graph();g.guard.bind();initial=len(g.calls)
    g.now+=.1;g.guard.check();assert len(g.calls)==initial
    g.guard.check(force=True);assert len(g.calls)==initial+3
    g.now+=.5;g.guard.check();assert len(g.calls)==initial+6


@pytest.mark.parametrize('mutation',[
    lambda g:g.maps.clear(),
    lambda g:g.maps.append(endpoint(4,'nav_msgs/msg/OccupancyGrid',node_name='map_server')),
    lambda g:g.transforms.pop(0),
    lambda g:g.transforms.append(endpoint(4,'tf2_msgs/msg/TFMessage')),
    lambda g:setattr(g.maps[0],'node_namespace','/another'),
    lambda g:setattr(g.maps[0],'topic_type','std_msgs/msg/String'),
    lambda g:setattr(g.maps[0],'endpoint_gid',[0]*24),
    lambda g:setattr(g.maps[0],'endpoint_gid',[True]*24),
    lambda g:setattr(g.maps[0],'endpoint_gid',[1]*16),
])
def test_missing_ambiguous_or_malformed_endpoint_never_binds(mutation):
    g=Graph();mutation(g)
    with pytest.raises(LocalizationSessionError):g.guard.bind()
    assert g.guard.report()['invalidated']


def test_map_change_while_sampling_tf_is_not_mixed_into_one_session():
    g=Graph()
    def publishers(topic):
        if topic=='/tf':g.maps[0].endpoint_gid=[9]*24
        return g.publishers(topic)
    with pytest.raises(LocalizationSessionError,match='during session sample'):
        read_publisher_session(publishers)


def test_discovery_failure_or_clock_reversal_is_sticky():
    g=Graph();g.guard.bind();g.now=9.
    with pytest.raises(LocalizationSessionError,match='clock'):g.guard.check()
    g.now=11.
    with pytest.raises(LocalizationSessionError):g.guard.check(force=True)
    def unavailable(topic):raise RuntimeError('graph error')
    broken=LocalizationSessionGuard(unavailable)
    with pytest.raises(LocalizationSessionError,match='discovery unavailable'):broken.bind()


def test_absence_then_return_does_not_auto_adopt_previous_session():
    g=Graph();g.guard.bind();old=g.maps;g.maps=[]
    with pytest.raises(LocalizationSessionError):g.guard.check(force=True)
    g.maps=old
    with pytest.raises(LocalizationSessionError):g.guard.check(force=True)


def test_unbound_guard_cannot_claim_readiness():
    g=Graph()
    with pytest.raises(LocalizationSessionError,match='not bound'):g.guard.check()
    with pytest.raises(LocalizationSessionError):g.guard.bind()
