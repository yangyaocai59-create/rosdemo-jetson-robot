"""Read-only Nav2 lifecycle, parameter and publisher observations.

Explicitly constructed with an owned node, spun by the original Runtime's
executor on another thread. No lifecycle transitions, goals, velocity output,
background threads, CLI or automatic service recovery. Graph identity is
cooperative evidence, NOT proof that a DDS endpoint belongs to a Linux PID.
"""
import copy
import math
from pathlib import Path
import re
import sys
import threading
import time

import yaml
from framework.authority_protocol import AuthorityError, identifier, integer, number
from runtime.control_observations import endpoint

NODES = ('collision_monitor', 'velocity_smoother', 'controller_server', 'planner_server', 'bt_navigator')
PUBLISHERS = {'raw':('/navigation/cmd_vel_raw','controller_server'),
              'guarded':('/navigation/cmd_vel_scan_guarded','scan_cmd_vel_guard')}


def expected_parameters(data, install_prefix):
    """The session's YAML plus the reviewed fixed launch overrides, not defaults.

    Check every explicitly configured parameter for the seven configured nodes,
    including namespaced costmaps; check additional launch-owned guards too.
    Unsupported YAML scopes fail instead of silently skipping their settings.
    """
    if not isinstance(data,bytes) or len(data)>131072:raise ValueError('bounded Nav2 YAML required')
    class Unique(yaml.SafeLoader):pass
    def mapping(loader,node,deep=False):
        result={}
        for key_node,value_node in node.value:
            key=loader.construct_object(key_node,deep=deep)
            if not isinstance(key,str) or key in result:raise ValueError('duplicate/invalid YAML key')
            result[key]=loader.construct_object(value_node,deep=deep)
        return result
    Unique.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,mapping)
    config=yaml.load(data,Loader=Unique)
    scopes={name:(name,) for name in NODES}
    scopes.update({key+'/'+key:(key,key) for key in ('local_costmap','global_costmap')})
    if not isinstance(config,dict) or set(config)!=set(NODES)|{'local_costmap','global_costmap'}:
        raise ValueError('unexpected Nav2 parameter node scopes')
    result={}
    def flatten(value,prefix='',depth=0):
        if not isinstance(value,dict) or depth>8:raise ValueError('bounded parameter nesting required')
        out={}
        for key,item in value.items():
            if re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',key) is None:raise ValueError('plain parameter keys required')
            name=prefix+key
            if isinstance(item,dict):out.update(flatten(item,name+'.',depth+1))
            else:
                validate_parameter(item)
                out[name]=item
        if len(out)>256:raise ValueError('too many configured parameters')
        return out
    for node,path in scopes.items():
        params=config
        for depth,key in enumerate(path):
            if not isinstance(params,dict) or key not in params:raise ValueError('missing parameter scope')
            if depth and set(params)!={key}:raise ValueError('unexpected nested parameter scope')
            params=params[key]
        if not isinstance(params,dict) or set(params)!={'ros__parameters'}:raise ValueError('invalid parameter scope')
        result[node]=flatten(params['ros__parameters'])
    share=Path(install_prefix)/'rosdemo_navigation/share/rosdemo_navigation'
    result['bt_navigator'].update(default_nav_to_pose_bt_xml=str(share/'behavior_trees/to_pose.xml'),
                                  default_nav_through_poses_bt_xml=str(share/'behavior_trees/through_poses.xml'))
    result['collision_monitor'].update(cmd_vel_in_topic='/navigation/cmd_vel_smoothed',
                                       cmd_vel_out_topic='/navigation/cmd_vel_collision')
    result['scan_cmd_vel_guard']=dict(input_topic='/navigation/cmd_vel_collision',
        output_topic='/navigation/cmd_vel_scan_guarded',scan_topic='/scan',scan_timeout_s=.35)
    result['lifecycle_manager_navigation']=dict(use_sim_time=False,autostart=False,node_names=list(NODES),
        bond_timeout=4.,attempt_respawn_reconnection=False)
    result['nav2_startup_guard']=dict(discovery_settle_s=3.,startup_timeout_s=35.)
    return result


def validate_parameter(value):
    if type(value) not in (bool,int,float,str,list):raise ValueError('unsupported parameter value')
    if type(value) is float and not math.isfinite(value):raise ValueError('nonfinite parameter')
    if type(value) is str and (len(value)>8192 or '\x00' in value):raise ValueError('invalid string parameter')
    if type(value) is list:
        if not value or len(value)>1024 or any(type(x) not in (bool,int,float,str) for x in value):
            raise ValueError('bounded nonempty scalar array required')
        if any(type(x) is not type(value[0]) for x in value):raise ValueError('homogeneous parameter array required')
        for item in value:validate_parameter(item)


def verify_parameters(expected,actual):
    if not isinstance(actual,dict) or set(actual)!=set(expected):raise AuthorityError('NAVIGATION_PARAMETERS_SCOPE_MISMATCH')
    def same(a,b):
        return type(a) is type(b) and (len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
            if isinstance(a,list) else a==b)
    for node,values in expected.items():
        if not isinstance(actual[node],dict) or set(actual[node])!=set(values):
            raise AuthorityError('NAVIGATION_PARAMETERS_SCOPE_MISMATCH')
        for key,value in values.items():
            if not same(value,actual[node][key]):
                error=AuthorityError('NAVIGATION_PARAMETER_MISMATCH')
                error.parameter=node+'.'+key
                raise error


def parameter_value(message):
    fields={1:'bool_value',2:'integer_value',3:'double_value',4:'string_value',
            6:'bool_array_value',7:'integer_array_value',8:'double_array_value',9:'string_array_value'}
    kind=message.type
    if type(kind) is not int or kind not in fields:raise ValueError('unset or unsupported ROS parameter type')
    value=getattr(message,fields[kind])
    if kind>=6:value=list(value)
    validate_parameter(value)
    return value


class RosNavigationProbe:
    def __init__(self,node,expected,*,clock=time.monotonic,timeout_s=.4):
        from lifecycle_msgs.srv import GetState
        from rcl_interfaces.srv import GetParameters
        from std_srvs.srv import Trigger
        self.node,self.clock=node,clock
        self.timeout=number(timeout_s,'navigation observation deadline',minimum=.01,maximum=.45)
        self.expected=copy.deepcopy(expected)
        self.lock=threading.Lock();self.closed=False;self.identity=None;self.clients={};self.cleanup_errors=[]
        self.types=(GetState,GetParameters,Trigger)
        self.names=tuple(sorted(set(NODES)|set(expected)|{'nav2_startup_guard'}))
        try:
            for kind,names,suffix,typ in (('state',NODES,'get_state',GetState),
                    ('parameters',self.expected,'get_parameters',GetParameters),
                    ('startup',('navigation',),'startup_ready',Trigger)):
                for name in names:
                    self.clients[kind,name]=node.create_client(typ,'/'+name+'/'+suffix)
        except BaseException:
            self.close();raise

    def _graph(self):
        seen=['/'.join([ns.strip('/'),name]).strip('/') for name,ns in self.node.get_node_names_and_namespaces()]
        for name in self.names:
            if seen.count(name)>1:raise AuthorityError('NAVIGATION_DUPLICATE_NODE')
            if seen.count(name)!=1:return None
        result={}
        for key,(topic,name) in PUBLISHERS.items():
            rows=self.node.get_publishers_info_by_topic(topic)
            if not rows:return None
            if len(rows)!=1:raise AuthorityError('NAVIGATION_DUPLICATE_PUBLISHER')
            row=rows[0]
            if row.node_name!=name or row.node_namespace!='/' or row.topic_type!='geometry_msgs/msg/Twist':
                raise AuthorityError('NAVIGATION_PUBLISHER_IDENTITY_MISMATCH')
            result[key]=endpoint(bytes(row.endpoint_gid).hex())
        return result

    def __call__(self,session,pid):
        identifier(session);integer(pid,'navigation owner pid',minimum=2)
        # One caller/one collection at a time. Do not queue stale inspections.
        if not self.lock.acquire(blocking=False):raise AuthorityError('NAVIGATION_PROBE_BUSY')
        futures={}
        try:
            if self.closed:raise AuthorityError('NAVIGATION_PROBE_CLOSED')
            if self.identity is not None and self.identity!=(session,pid):raise AuthorityError('NAVIGATION_PROBE_OWNER_CHANGED')
            self.identity=(session,pid)
            began=number(self.clock(),'navigation probe time');wall=time.monotonic()
            graph=self._graph()
            if graph is None or not all(c.service_is_ready() for c in self.clients.values()):return None
            GetState,GetParameters,Trigger=self.types
            for key,client in self.clients.items():
                kind,name=key
                request=(GetState if kind=='state' else GetParameters if kind=='parameters' else Trigger).Request()
                if kind=='parameters':request.names=list(self.expected[name])
                futures[key]=client.call_async(request)
            while not all(f.done() for f in futures.values()):
                now=number(self.clock(),'navigation probe time')
                if now<began:raise AuthorityError('NAVIGATION_PROBE_CLOCK_REGRESSED')
                if now-began>=self.timeout or time.monotonic()-wall>=self.timeout:return None
                time.sleep(.002)
            now=number(self.clock(),'navigation probe time')
            if now<began:raise AuthorityError('NAVIGATION_PROBE_CLOCK_REGRESSED')
            if now-began>=self.timeout or time.monotonic()-wall>=self.timeout:return None
            if self._graph()!=graph:raise AuthorityError('NAVIGATION_GRAPH_CHANGED_DURING_PROBE')
            states={};parameters={};startup=False
            for (kind,name),future in futures.items():
                response=future.result()
                if response is None:raise AuthorityError('NAVIGATION_PROBE_RESPONSE_MISSING')
                if kind=='state':states[name]=response.current_state.id
                elif kind=='startup':startup=response.success is True
                else:
                    if len(response.values)!=len(self.expected[name]):raise AuthorityError('NAVIGATION_PARAMETER_RESPONSE_SIZE')
                    parameters[name]={key:parameter_value(value) for key,value in zip(self.expected[name],response.values)}
            if not startup or any(type(s) is not int or s!=3 for s in states.values()):return None
            verify_parameters(self.expected,parameters)
            return dict(navigation_session_id=session,generated_monotonic_s=began,startup_ready=True,
                        lifecycle_states=states,source_endpoints=graph,parameter_values=parameters)
        finally:
            active_error=sys.exc_info()[0] is not None
            errors=[]
            try:
                for key,future in futures.items():
                    # Remove request registrations too; Future.cancel alone can
                    # leave pending request entries in an rclpy Client.
                    try:self.clients[key].remove_pending_request(future)
                    except Exception:errors.append('remove:'+key[0]+':'+key[1])
                    try:
                        if not future.done():future.cancel()
                    except Exception:errors.append('cancel:'+key[0]+':'+key[1])
                if errors:self.closed=True;self.cleanup_errors=errors
            finally:self.lock.release()
            if errors and not active_error:raise AuthorityError('NAVIGATION_PROBE_CLEANUP_UNCONFIRMED')

    def close(self):
        with self.lock:
            self.closed=True
            failed=[]
            for key,client in list(self.clients.items()):
                try:
                    if self.node.destroy_client(client) is False:raise RuntimeError('client cleanup rejected')
                    del self.clients[key]
                except Exception:failed.append(key)
            if failed:raise AuthorityError('NAVIGATION_PROBE_CLIENT_CLEANUP_UNCONFIRMED')
