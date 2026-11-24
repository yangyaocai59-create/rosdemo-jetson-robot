"""Actual startup checks must survive Python optimization; no ROS/hardware."""
import ast
import math
import sys
import time
from pathlib import Path
from types import SimpleNamespace as S
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.errors import require,TaskError,supervisor_error


def block(optimize):
    tree=ast.parse((Path(__file__).resolve().parents[1]/'run_object_search.py').read_text())
    main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
    setup=next(n for n in main.body if isinstance(n,ast.Try) and any(
        isinstance(x,ast.Expr) and isinstance(x.value,ast.Call) and
        ast.unparse(x.value.func)=='bind_localization_session' for x in n.body))
    end=next(i for i,n in enumerate(setup.body) if isinstance(n,ast.Expr) and
             isinstance(n.value,ast.Call) and ast.unparse(n.value.func)=='bind_localization_session')
    return compile(ast.fix_missing_locations(ast.Module(body=[next(n for n in main.body if isinstance(n,ast.FunctionDef) and n.name=='verify_paused_supervisor')]+setup.body[:end+1],type_ignores=[])),
                   '<production-search-start>','exec',optimize=optimize)


def fixture():
    calls=[]
    state={'external_navigation':True,'motion_output':True,'enabled':False,
           'ready_error':None,'max_run_s':600.,'patrol_bounds':[0,6,-9,1]}
    graph={'/cmd_vel':[S(node_name='rosdemo_base_driver')],
           '/central_patrol/heartbeat':[S(node_name='exploration_session')]}
    publishers=['scan_cmd_vel_guard'];manual=[]
    node=S(begin=time.monotonic()-1,rows={'/exploration/state':[{'elapsed_s':1.}]},state=state,summary=lambda:{'publishers':{'/cmd_vel':publishers}},
           get_subscriptions_info_by_topic=lambda topic:graph[topic],
           get_publishers_info_by_topic=lambda topic:manual)
    ns=dict(time=time,require=require,supervisor_error=supervisor_error,math=math,n=node,health_sender=None,
            nav=S(wait_for_server=lambda **kw:True),spin=lambda _:calls.append('spin'),
            a=S(max_seconds=600.),environment={'rectangle':[0,6,-9,1]},
            bind_localization_session=lambda:calls.append('bind'))
    return ns,calls,state,graph,publishers,manual


@pytest.mark.parametrize('optimize',[0,2])
@pytest.mark.parametrize('change,reason',[
    ('navigation','NAVIGATION_SERVER_UNAVAILABLE'),('mode','SUPERVISOR_MODE_MISMATCH'),
    ('enabled','SUPERVISOR_MODE_MISMATCH'),('duration','SUPERVISOR_DURATION_MISMATCH'),
    ('fault','BASE_FAULT'),('publishers','VELOCITY_PUBLISHER_CONFLICT'),
    ('chassis','CHASSIS_SUBSCRIBER_CONFLICT'),('bounds','SUPERVISOR_BOUNDS_MISMATCH'),
    ('heartbeat','SUPERVISOR_HEARTBEAT_CONFLICT'),('manual','MANUAL_CONTROL_CONFLICT'),('stale','SUPERVISOR_STATE_STALE'),
])
def test_runtime_preconditions_remain_active_under_optimization(optimize,change,reason):
    ns,calls,state,graph,publishers,manual=fixture()
    if change=='navigation':ns['nav'].wait_for_server=lambda **kw:False
    elif change=='mode':state['motion_output']='true'
    elif change=='enabled':state.pop('enabled')
    elif change=='duration':state['max_run_s']=float('nan')
    elif change=='fault':state.update(ready_error='fault',status_schema_version=2,ready_error_code='BASE_FAULT')
    elif change=='publishers':publishers.append('unowned')
    elif change=='chassis':graph['/cmd_vel'].append(S(node_name='rosdemo_base_driver'))
    elif change=='bounds':state['patrol_bounds']=[0,4,-2,1]
    elif change=='heartbeat':graph['/central_patrol/heartbeat'].clear()
    elif change=='manual':manual.append(S(node_name='keyboard'))
    elif change=='stale':ns['n'].rows['/exploration/state'].clear()
    with pytest.raises(TaskError) as exc:exec(block(optimize),ns)
    assert exc.value.detail['reason']==reason and 'bind' not in calls


def test_valid_setup_reaches_binding_and_source_has_no_optimizable_assertions():
    ns,calls,*_=fixture();exec(block(2),ns)
    assert calls==['spin','bind']
    tree=ast.parse((Path(__file__).resolve().parents[1]/'run_object_search.py').read_text())
    assert not any(isinstance(n,ast.Assert) for n in ast.walk(tree))


def test_new_health_mode_refuses_the_legacy_bypass_output_and_accepts_only_final_guard():
    ns,calls,_,_,publishers,_=fixture();ns['health_sender']=object()
    with pytest.raises(TaskError) as exc:exec(block(2),ns)
    assert exc.value.detail['reason']=='VELOCITY_PUBLISHER_CONFLICT' and 'bind' not in calls
    calls.clear();publishers[:]=['foundation_lease_guard'];exec(block(2),ns)
    assert calls==['spin','bind']
