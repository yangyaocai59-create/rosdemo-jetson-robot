"""Run production map-probe block with fake ROS and temporary disk inputs."""
import ast
import sys
from pathlib import Path
from types import SimpleNamespace as S
import hashlib

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.map_bundle import snapshot_with_spin,MapBundleError
from framework.localization_session import LocalizationSessionGuard,LocalizationSessionError


def block():
    tree=ast.parse((Path(__file__).resolve().parents[1]/'preflight.py').read_text())
    main=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='main')
    start=next(i for i,x in enumerate(main.body) if isinstance(x,ast.Assign)
               and any(isinstance(t,ast.Name) and t.id=='loaded_map' for t in x.targets))
    end=next(i for i,x in enumerate(main.body) if isinstance(x,ast.Assign)
             and any(isinstance(t,ast.Name) and t.id=='conflict' for t in x.targets))
    return compile(ast.fix_missing_locations(ast.Module(body=main.body[start:end],type_ignores=[])),
                   '<production-map-probe>','exec')


def probe(tmp_path,change=None):
    prefix=tmp_path/'map';Path(str(prefix)+'.pgm').write_bytes(b'temporary map')
    Path(str(prefix)+'.yaml').write_text('image: map.pgm\nresolution: 0.05\norigin: [0, 0, 0]\n')
    for ext in ('.posegraph','.data'):Path(str(prefix)+ext).write_bytes(b'fake graph')
    maps=[S(node_name='slam_toolbox',node_namespace='/',
            topic_type='nav_msgs/msg/OccupancyGrid',endpoint_gid=[1]*24)]
    transforms=[S(node_name='slam_toolbox',node_namespace='/',
                  topic_type='tf2_msgs/msg/TFMessage',endpoint_gid=[2]*24)]
    def call(request):
        if change:change(maps,transforms)
        return S(result=lambda:S(values=[S(type=4,string_value=str(prefix)),S(type=4,string_value='localization')]))
    client=S(wait_for_service=lambda **kw:True,call_async=call)
    node=S(get_publishers_info_by_topic=lambda topic:maps if topic=='/map' else transforms,
           create_client=lambda *args:client)
    ns=dict(a=S(task='find_object'),n=node,Path=Path,hashlib=hashlib,issues=[],
            LocalizationSessionGuard=LocalizationSessionGuard,LocalizationSessionError=LocalizationSessionError,
            GetParameters=S(Request=lambda **kw:kw),snapshot_with_spin=snapshot_with_spin,MapBundleError=MapBundleError,
            rclpy=S(spin_once=lambda *args,**kw:None,spin_until_future_complete=lambda *args,**kw:None))
    exec(block(),ns)
    return ns


def test_stable_probe_reports_bound_endpoint_sample_without_live_map_claim(tmp_path):
    ns=probe(tmp_path)
    assert not ns['issues']
    loaded=ns['loaded_map']
    assert loaded['sha256']==hashlib.sha256(b'temporary map').hexdigest()
    assert loaded['publisher_session']['expected']['map_gid']=='01'*24
    assert loaded['publisher_session']['live_map_contents_verified'] is False


def test_restart_during_map_parameter_query_invalidates_preflight_map(tmp_path):
    ns=probe(tmp_path,lambda maps,tf:setattr(maps[0],'endpoint_gid',[9]*24))
    assert ns['loaded_map'] is None and ns['issues']


def test_extra_map_publisher_after_query_invalidates_preflight_map(tmp_path):
    ns=probe(tmp_path,lambda maps,tf:maps.append(maps[0]))
    assert ns['loaded_map'] is None and ns['issues']
