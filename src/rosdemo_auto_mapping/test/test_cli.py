"""Review generated deployment configs without executing launch or hardware."""
from pathlib import Path
import sys,json
from types import SimpleNamespace
import pytest,yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping import cli


def invoke(tmp_path,monkeypatch,args,operation='launch'):
    pkg=Path(__file__).resolve().parents[1];ws=pkg.parents[1];calls=[]
    monkeypatch.setattr(cli,'BASE',tmp_path/'sessions')
    monkeypatch.setattr(cli,'get_package_share_directory',lambda name:str(pkg if name=='rosdemo_auto_mapping' else ws/'src'/name))
    monkeypatch.setattr(cli.subprocess,'run',lambda *a,**k:SimpleNamespace(stdout='fixture versions\n'))
    monkeypatch.setattr(cli.os,'execvp',lambda *a:calls.append(a))
    monkeypatch.setattr(sys,'argv',['room_mapping',operation,*args])
    for key in ['ROS_DOMAIN_ID','ROS_LOCALHOST_ONLY','RMW_IMPLEMENTATION','FASTRTPS_DEFAULT_PROFILES_FILE','ROOM_SESSION_LOG','RMW_FASTRTPS_PUBLICATION_MODE','RMW_FASTRTPS_USE_QOS_FROM_XML']:
        monkeypatch.setenv(key,'test-before')
    cli.main();return calls


def test_fresh_room_does_not_load_old_map_and_remains_paused(tmp_path,monkeypatch):
    calls=invoke(tmp_path,monkeypatch,['--name','test_room','--real']);folder=tmp_path/'sessions/test_room'
    m=yaml.safe_load((folder/'mapper.yaml').read_text())['slam_toolbox']['ros__parameters'];meta=json.loads((folder/'session.json').read_text());assert 'map_file_name' not in m and 'map_start_pose' not in m
    assert meta['starts_paused'] and meta['fresh_map'] and meta['real_output'];assert calls and calls[0][0]=='bash'
    cfg=yaml.safe_load((folder/'nav2.yaml').read_text());assert cfg['controller_server']['ros__parameters']['FollowPath']['desired_linear_vel']==.15
    assert m['minimum_travel_distance']==0.0 and m['minimum_time_interval']==1.0
    assert 'min_pass_through' not in m  # Preserve SLAM's existing confidence default.
    assert meta['dds_publication_mode']=='ASYNCHRONOUS'
    assert cli.os.environ['RMW_FASTRTPS_PUBLICATION_MODE']=='ASYNCHRONOUS'
    assert cli.os.environ['RMW_FASTRTPS_USE_QOS_FROM_XML']=='0'


def test_rectangle_applies_both_costmap_filters(tmp_path,monkeypatch):
    invoke(tmp_path,monkeypatch,['--name','test_box','--bounds','-3','3','-3','3'])
    folder=tmp_path/'sessions/test_box';m=yaml.safe_load((folder/'nav2.yaml').read_text())
    for name in ['global_costmap','local_costmap']:
        p=m[name][name]['ros__parameters'];assert p['filters']==['room_keepout'] and p['room_keepout']['filter_info_topic']=='/auto_mapping/boundary_info'
    assert yaml.safe_load((folder/'room.yaml').read_text())['mode']=='rectangle'


def test_existing_session_never_overwritten(tmp_path,monkeypatch):
    invoke(tmp_path,monkeypatch,['--name','same']);old=(tmp_path/'sessions/same/room.yaml').read_bytes()
    with pytest.raises(RuntimeError,match='already exists'):invoke(tmp_path,monkeypatch,['--name','same'])
    assert (tmp_path/'sessions/same/room.yaml').read_bytes()==old


def test_forward_right_corner_launch_preserves_ros_coordinates_and_pause(tmp_path,monkeypatch):
    invoke(tmp_path,monkeypatch,['--name','right9_forward6','--forward','6','--right','9','--minutes','5'])
    folder=tmp_path/'sessions/right9_forward6';c=yaml.safe_load((folder/'room.yaml').read_text());m=json.loads((folder/'session.json').read_text())
    assert c['mode']=='rectangle' and c['rectangle_anchor']=='start_corner'
    assert c['rectangle']==[0.,6.,-9.,0.] and m['starts_paused']
    assert not m['corner_entry_completed'] and c['max_duration_s']==300.
    for n in ['global_costmap','local_costmap']:
        assert yaml.safe_load((folder/'nav2.yaml').read_text())[n][n]['ros__parameters']['filters']==['room_keepout']


@pytest.mark.parametrize('args',[
    ['--forward','6'],['--right','9'],['--forward','6','--right','-9'],
    ['--forward','6','--right','9','--mode','room'],
    ['--forward','6','--right','9','--bounds','-3','3','-3','3'],
    ['--left','1'],['--forward','6','--right','9','--left','-1']])
def test_corner_cli_rejects_ambiguous_or_invalid_region(tmp_path,monkeypatch,args):
    with pytest.raises(ValueError):invoke(tmp_path,monkeypatch,['--name','bad',*args])


def test_front_right_and_left_rectangle_keeps_full_left_extent(tmp_path,monkeypatch):
    invoke(tmp_path,monkeypatch,['--name','forward6_left1_right9','--forward','6','--left','1','--right','9'],operation='run')
    folder=tmp_path/'sessions/forward6_left1_right9'
    config=yaml.safe_load((folder/'room.yaml').read_text())
    meta=json.loads((folder/'session.json').read_text())
    assert config['rectangle']==[0.,6.,-9.,1.]
    assert meta['bounds']==[-1.,7.,-10.,2.] and meta['fresh_map']
    assert meta['original_start_pose'] is None and meta['visited_viewpoints']==[]


def test_corner_resume_does_not_reopen_entry_patch(tmp_path,monkeypatch):
    import hashlib
    invoke(tmp_path,monkeypatch,['--name','first','--forward','6','--right','9'])
    first=tmp_path/'sessions/first';c=yaml.safe_load((first/'room.yaml').read_text());prefix=str(first/'map');files={}
    for ext in ['.yaml','.pgm','.posegraph','.data']:
        path=Path(prefix+ext);path.write_bytes(b'fixture');files[ext]={'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    views=[{'x':1.,'y':-1.,'yaw':.5,'frontier_x':1.5,'frontier_y':-1.}]
    saved={'map_prefix':prefix,'files':files,'pose_fresh_at_save':True,'last_pose':[2.,-2.,0.],'start_pose':[0.,0.,.12],'config':c,'corner_entry_completed':True,'visited_viewpoints':views}
    meta=first/'latest_saved.json';meta.write_text(json.dumps(saved))
    invoke(tmp_path,monkeypatch,['--name','continued','--config',str(first/'room.yaml'),'--resume',str(meta),'--same-pose'])
    assert json.loads((tmp_path/'sessions/continued/session.json').read_text())['corner_entry_completed']
    assert json.loads((tmp_path/'sessions/continued/session.json').read_text())['original_start_pose']==[0.,0.,.12]
    assert json.loads((tmp_path/'sessions/continued/session.json').read_text())['visited_viewpoints']==views


def test_run_queues_start_and_default_home_return(tmp_path,monkeypatch):
    invoke(tmp_path,monkeypatch,['--name','one_command','--forward','6','--right','9','--real'],operation='run')
    folder=tmp_path/'sessions/one_command';meta=json.loads((folder/'session.json').read_text());c=yaml.safe_load((folder/'room.yaml').read_text())
    assert meta['autostart'] and not meta['starts_paused'] and meta['real_output']
    assert c['max_duration_s']==600 and c['auto_return_to_start'] and c['return_timeout_s']==180


def test_no_return_is_an_explicit_override(tmp_path,monkeypatch):
    invoke(tmp_path,monkeypatch,['--name','inspect','--no-return'],operation='run')
    assert not yaml.safe_load((tmp_path/'sessions/inspect/room.yaml').read_text())['auto_return_to_start']


def test_global_planner_reserves_stop_zone_without_changing_local_body_or_gates(tmp_path,monkeypatch):
    import copy
    pkg=Path(__file__).resolve().parents[1];old=yaml.safe_load((pkg.parents[1]/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_text())
    invoke(tmp_path,monkeypatch,['--name','stop_clearance','--forward','6','--right','9'])
    nav=yaml.safe_load((tmp_path/'sessions/stop_clearance/nav2.yaml').read_text())
    g=nav['global_costmap']['global_costmap']['ros__parameters']
    assert g['footprint']=='[]' and g['robot_radius']==.5 and g['inflation_layer']['inflation_radius']>=.7
    for name in ['collision_monitor','velocity_smoother','controller_server']:
        assert nav[name]==old[name]
    local=copy.deepcopy(nav['local_costmap']);local['local_costmap']['ros__parameters'].pop('filters');local['local_costmap']['ros__parameters'].pop('room_keepout')
    assert local==old['local_costmap']


def test_modified_stop_polygon_requires_matching_planning_clearance(tmp_path,monkeypatch):
    from rosdemo_auto_mapping.core import configure_planning_clearance
    pkg=Path(__file__).resolve().parents[1];nav=yaml.safe_load((pkg.parents[1]/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_text());c=yaml.safe_load((pkg/'config/room.yaml').read_text())
    nav['collision_monitor']['ros__parameters']['PolygonStop']['points'][0]=.6
    with pytest.raises(ValueError,match='enclose'):configure_planning_clearance(nav,c)


def test_resume_interrupted_return_retains_stage_and_original_home(tmp_path,monkeypatch):
    import hashlib
    invoke(tmp_path,monkeypatch,['--name','old','--forward','6','--right','9'])
    old=tmp_path/'sessions/old';c=yaml.safe_load((old/'room.yaml').read_text());prefix=str(old/'map');files={}
    for ext in ['.yaml','.pgm','.posegraph','.data']:
        f=Path(prefix+ext);f.write_bytes(b'fixture');files[ext]={'sha256':hashlib.sha256(f.read_bytes()).hexdigest()}
    saved={'map_prefix':prefix,'files':files,'pose_fresh_at_save':True,'last_pose':[2.,-2.,1.],'start_pose':[0.,0.,.3],'config':c,'corner_entry_completed':True,'mapping_complete':True,'mapping_finish_reason':'reachable_frontiers_exhausted_stable','return_state':'FAILED'}
    dest=old/'latest_saved.json';dest.write_text(json.dumps(saved))
    invoke(tmp_path,monkeypatch,['--name','recovery','--config',str(old/'room.yaml'),'--resume',str(dest),'--same-pose'],operation='run')
    meta=json.loads((tmp_path/'sessions/recovery/session.json').read_text());assert meta['resume_stage']=='return' and meta['resume_mapping_complete'] and meta['original_start_pose']==[0.,0.,.3]
    with pytest.raises(ValueError,match='verify a changed initial pose'):
        invoke(tmp_path,monkeypatch,['--name','unsafe','--config',str(old/'room.yaml'),'--resume',str(dest),'--initial-pose','1','-1','0'],operation='run')
