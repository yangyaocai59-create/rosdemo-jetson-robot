from pathlib import Path
from types import SimpleNamespace
import hashlib,json,sys
import pytest,yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.saved_localization import verify_saved,launch_localization


def saved_fixture(tmp_path):
    source=tmp_path/'mapping';source.mkdir();prefix=source/'map_002';files={}
    for ext in ['.yaml','.pgm','.posegraph','.data']:
        p=Path(str(prefix)+ext);p.write_bytes(b'original map '+ext.encode());files[ext]={'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
    config={'slam_toolbox':{'ros__parameters':{'map_frame':'map','odom_frame':'odom','base_frame':'base_footprint','scan_topic':'/scan','use_sim_time':False,'mode':'mapping','restamp_tf':True,'occupancy_grid_snapshot':True}}}
    (source/'mapper.yaml').write_text(yaml.safe_dump(config));saved={'map_prefix':str(prefix),'files':files,'pose_fresh_at_save':True,'last_pose':[.1,-.2,.3],'start_pose':[0.,0.,0.],'session_directory':str(source)};p=source/'latest_saved.json';p.write_text(json.dumps(saved));return p,saved


def test_stationary_reload_keeps_mapping_pointer_and_original_map_unchanged(tmp_path,monkeypatch):
    source,saved=saved_fixture(tmp_path);base=tmp_path/'sessions';base.mkdir();(base/'latest_session.txt').write_text('original mapping session\n');before=source.read_bytes();calls=[]
    import rosdemo_auto_mapping.saved_localization as module
    monkeypatch.setattr(module.os,'execvp',lambda *args:calls.append(args));monkeypatch.setattr(module,'get_package_share_directory',lambda name:'/fixture/'+name)
    for key in ['ROS_DOMAIN_ID','ROS_LOCALHOST_ONLY','RMW_IMPLEMENTATION','FASTRTPS_DEFAULT_PROFILES_FILE','FASTDDS_DEFAULT_PROFILES_FILE','RMW_FASTRTPS_PUBLICATION_MODE','RMW_FASTRTPS_USE_QOS_FROM_XML','ROOM_SESSION_LOG']:monkeypatch.setenv(key,'before')
    launch_localization(SimpleNamespace(saved=source,same_pose=True,initial_pose=None,name='test_localize'),base)
    folder=base/'localization_runs/test_localize';p=yaml.safe_load((folder/'localization.yaml').read_text())['slam_toolbox']['ros__parameters'];meta=json.loads((folder/'session.json').read_text())
    assert p['mode']=='localization' and p['map_file_name']==saved['map_prefix'] and p['map_start_pose']==saved['last_pose']
    assert p['restamp_tf'] and p['occupancy_grid_snapshot'] and p['minimum_travel_distance']==0
    assert not meta['motion_enabled'] and not meta['navigation_started'] and not meta['new_mapping_started']
    assert meta['velocity_subscription']=='/relocalization/cmd_vel_disabled'
    assert calls and 'saved_localization.launch.py' in calls[0][1]
    assert source.read_bytes()==before and (base/'latest_session.txt').read_text()=='original mapping session\n'
    verify_saved(source,True,None)


def test_reload_rejects_changed_map(tmp_path):
    source,saved=saved_fixture(tmp_path);Path(saved['map_prefix']+'.data').write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='missing or changed'):verify_saved(source,True,None)


def test_reload_requires_fresh_saved_pose_or_explicit_finite_pose(tmp_path):
    source,saved=saved_fixture(tmp_path);saved['pose_fresh_at_save']=False;source.write_text(json.dumps(saved))
    with pytest.raises(ValueError,match='not fresh'):verify_saved(source,True,None)
    assert verify_saved(source,False,[1.,2.,.5])[1]==[1.,2.,.5]
    for pose in [[1.,2.,float('nan')],[1.,2.],[True,0.,0.]]:
        with pytest.raises(ValueError,match='finite'):verify_saved(source,False,pose)


def test_shutdown_only_when_exit_is_unexpected():
    from rosdemo_auto_mapping.launch_safety import shutdown_on_unexpected_exit
    callback=shutdown_on_unexpected_exit('recorder exited')
    assert len(callback(None,SimpleNamespace(is_shutdown=False)))==1
    assert callback(None,SimpleNamespace(is_shutdown=True))==[]


def test_nested_supervisor_exit_has_same_shutdown_guard():
    import importlib.util
    path=Path(__file__).resolve().parents[3]/'src/rosdemo_exploration/launch/bringup.launch.py'
    spec=importlib.util.spec_from_file_location('guarded_bringup',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert len(module.supervisor_exit(None,SimpleNamespace(is_shutdown=False)))==1
    assert module.supervisor_exit(None,SimpleNamespace(is_shutdown=True))==[]
