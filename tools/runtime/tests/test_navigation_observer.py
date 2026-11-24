"""Read-only observation contract and bounded client cleanup, without ROS."""
import copy
from concurrent.futures import Future
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest
import yaml

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
from framework.authority_protocol import AuthorityError
from runtime.navigation_observer import (NODES, PUBLISHERS, RosNavigationProbe,
    expected_parameters, parameter_value, verify_parameters)


def configured():
    return expected_parameters((ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_bytes(),'/fixed/install')


def message(value):
    types={bool:(1,'bool_value'),int:(2,'integer_value'),float:(3,'double_value'),str:(4,'string_value')}
    if isinstance(value,list):
        kind,field=types[type(value[0])];kind+=5;field=field.replace('_value','_array_value')
    else:kind,field=types[type(value)]
    return NS(type=kind,**{field:copy.deepcopy(value)})


class FakeNode:
    def __init__(self,expected):
        self.expected=expected;self.clients=[];self.pending=False;self.inactive=False
        self.ready=True;self.node_missing=False;self.duplicate=False;self.wrong_publisher=False
        self.publisher_missing=False;self.changed_graph=False;self.graph_reads=0;self.fail_dispatch=False
    def create_client(self,typ,name):
        outer=self
        class Client:
            removed=[]
            def service_is_ready(self):return outer.ready
            def call_async(self,request):
                if outer.fail_dispatch and name=='/navigation/startup_ready':raise OSError('dispatch')
                future=Future()
                if outer.pending:return future
                if name.endswith('/get_state'):result=NS(current_state=NS(id=2 if outer.inactive else 3))
                elif name.endswith('/startup_ready'):result=NS(success=True)
                else:
                    key=name.strip('/').removesuffix('/get_parameters')
                    result=NS(values=[message(outer.expected[key][param]) for param in request.names])
                future.set_result(result);return future
            def remove_pending_request(self,future):self.removed.append(future)
        result=Client();result.removed=[];result.name=name;result.destroyed=False
        self.clients.append(result);return result
    def destroy_client(self,client):client.destroyed=True
    def get_node_names_and_namespaces(self):
        self.graph_reads+=1
        keys=list(self.expected)
        if self.node_missing:keys.remove('controller_server')
        if self.duplicate:keys.append('controller_server')
        return [(key.rsplit('/',1)[-1],'/'+key.rsplit('/',1)[0] if '/' in key else '/') for key in keys]
    def get_publishers_info_by_topic(self,topic):
        if self.publisher_missing:return []
        key=next(k for k,(t,_) in PUBLISHERS.items() if t==topic)
        value=3 if self.changed_graph and self.graph_reads>=2 else 1 if key=='raw' else 2
        return [NS(node_name='wrong' if self.wrong_publisher else PUBLISHERS[key][1],node_namespace='/',
                   topic_type='geometry_msgs/msg/Twist',endpoint_gid=bytes([value]*24))]


def make_probe(monkeypatch):
    typ=NS(Request=NS)
    for module,names in (('lifecycle_msgs.srv',('GetState',)),('rcl_interfaces.srv',('GetParameters',)),
                         ('std_srvs.srv',('Trigger',))):
        monkeypatch.setitem(sys.modules,module,NS(**{name:typ for name in names}))
    expected=configured();node=FakeNode(copy.deepcopy(expected))
    probe=RosNavigationProbe(node,expected,clock=lambda:10.,timeout_s=.015)
    return node,probe


def test_configuration_includes_costmaps_guards_and_launch_overrides():
    expected=configured()
    assert expected['collision_monitor']['cmd_vel_out_topic']=='/navigation/cmd_vel_collision'
    assert expected['scan_cmd_vel_guard']['output_topic']=='/navigation/cmd_vel_scan_guarded'
    assert expected['controller_server']['FollowPath.desired_linear_vel']==.15
    assert expected['local_costmap/local_costmap']['obstacle_layer.scan.topic']=='/scan'
    assert expected['bt_navigator']['default_nav_to_pose_bt_xml'].startswith('/fixed/install/')
    assert expected['lifecycle_manager_navigation']['autostart'] is False
    verify_parameters(expected,copy.deepcopy(expected))


@pytest.mark.parametrize('change',['bool_int','float_int','array_type','missing_node','extra_node','missing_param','wrong_output'])
def test_parameter_readback_never_coerces_values_or_ignores_missing_fields(change):
    expected=configured();actual=copy.deepcopy(expected)
    if change=='bool_int':actual['controller_server']['use_sim_time']=0
    elif change=='float_int':actual['controller_server']['controller_frequency']=20
    elif change=='array_type':actual['velocity_smoother']['max_velocity'][1]=0
    elif change=='missing_node':del actual['global_costmap/global_costmap']
    elif change=='extra_node':actual['other']={}
    elif change=='missing_param':del actual['controller_server']['use_sim_time']
    else:actual['scan_cmd_vel_guard']['output_topic']='/cmd_vel'
    with pytest.raises(AuthorityError):verify_parameters(expected,actual)


@pytest.mark.parametrize('change',['duplicate','unknown_scope','nested_scope','nan','mixed_array','empty_array'])
def test_unsupported_configuration_is_not_partially_verified(change):
    data=(ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_bytes()
    config=yaml.safe_load(data)
    if change=='duplicate':data+=b'controller_server: {}\n'
    else:
        if change=='unknown_scope':config['other']={'ros__parameters':{}}
        elif change=='nested_scope':config['local_costmap']['wrong']={}
        elif change=='nan':config['controller_server']['ros__parameters']['controller_frequency']=float('nan')
        else:config['velocity_smoother']['ros__parameters']['max_velocity']=[.15,0,.4] if change=='mixed_array' else []
        data=yaml.safe_dump(config).encode()
    with pytest.raises(ValueError):expected_parameters(data,'/fixed/install')


def test_actual_probe_reads_each_service_once_and_is_identity_bound(monkeypatch):
    node,probe=make_probe(monkeypatch)
    result=probe('session',123)
    assert result['startup_ready'] and result['parameter_values']==configured()
    assert all(len(c.removed)==1 for c in node.clients)
    assert set(result['lifecycle_states'])==set(NODES)
    assert all(c.name.endswith(('/get_state','/get_parameters','/startup_ready')) for c in node.clients)
    with pytest.raises(AuthorityError,match='OWNER_CHANGED'):probe('new-session',123)
    probe.close();assert all(c.destroyed for c in node.clients)
    with pytest.raises(AuthorityError,match='CLOSED'):probe('session',123)


@pytest.mark.parametrize('change',['pending','inactive','not_ready','node_missing','publisher_missing',
                                   'duplicate','wrong_publisher','changed_graph','parameters','dispatch'])
def test_incomplete_or_changed_observation_cannot_report_ready_and_drops_pending_requests(monkeypatch,change):
    node,probe=make_probe(monkeypatch)
    if change in ('pending','inactive','node_missing','publisher_missing','duplicate','wrong_publisher','changed_graph'):
        setattr(node,change,True)
    elif change=='not_ready':node.ready=False
    elif change=='parameters':node.expected['controller_server']['FollowPath.desired_linear_vel']=.9
    elif change=='dispatch':node.fail_dispatch=True
    if change in ('duplicate','wrong_publisher','changed_graph','parameters','dispatch'):
        with pytest.raises((AuthorityError,OSError)):probe('session',123)
    else:assert probe('session',123) is None
    if change in ('pending','inactive','changed_graph','parameters'):
        assert all(len(c.removed)==1 for c in node.clients)
        assert all(f.done() for c in node.clients for f in c.removed)
    if change=='dispatch':assert all(len(c.removed)==1 for c in node.clients[:-1])
    assert probe.lock.acquire(blocking=False);probe.lock.release();probe.close()


@pytest.mark.parametrize('value',[0,5,10])
def test_unset_byte_array_and_unknown_ros_parameter_types_are_rejected(value):
    with pytest.raises(ValueError):parameter_value(NS(type=value))


def test_failed_request_cleanup_attempts_other_clients_and_disables_probe(monkeypatch):
    node,probe=make_probe(monkeypatch)
    def fail(_):raise OSError('pending client error')
    node.clients[0].remove_pending_request=fail
    with pytest.raises(AuthorityError,match='CLEANUP_UNCONFIRMED'):probe('session',123)
    assert all(len(c.removed)==1 for c in node.clients[1:])
    assert probe.cleanup_errors and probe.closed
    with pytest.raises(AuthorityError,match='CLOSED'):probe('session',123)
    probe.close();assert all(c.destroyed for c in node.clients)
