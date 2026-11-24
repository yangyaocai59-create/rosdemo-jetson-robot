"""Original Runtime/Nav2 ownership. Fake graph ports; no robot/ROS launch."""
import copy
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from test_mapping_task_binding import assembled
from test_mapping_component import ENV, ROOT
from test_mapping_preparation import Child
from framework.authority_protocol import AuthorityError
from runtime.manager import watched_name
from runtime.navigation_session import EXECUTABLE, LAUNCH, MARKER, PROFILE, CAPABILITY, NODES


def artifacts(root, edit=None):
    for target, source in ((LAUNCH, 'src/rosdemo_navigation/launch/navigation.launch.py'),
            (PROFILE, 'src/rosdemo_navigation/config/fastdds_udp.xml'),
            (MARKER, 'src/rosdemo_navigation/navigation_owner_api.json')):
        path = root/target; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT/source).read_bytes())
    path = root/EXECUTABLE; path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/false\n'); path.chmod(0o500)
    if edit: edit(root)


def make_navigation(tmp_path, edit=None):
    parts = assembled(tmp_path, install_edit=lambda root: artifacts(root, edit),
                      extra_packages=('rosdemo_navigation','rosdemo_motion_guard'))
    r, component, mapper, ctx, coord, context_id, folder = parts
    calls, finishes, now = [], [], [10.]
    child = Child(); child.pid = 987655  # Distinct from original mapper.
    def spawn(*args, **kwargs): calls.append((args, kwargs)); return child
    r.spawn = spawn; r.clock = lambda: now[0]
    def zero(session):
        return dict(navigation_session_id=session, generated_monotonic_s=now[0],
                    final_output_zero=True, wheels_stopped=True, producer_quiescent=True)
    def probe(session, pid):
        assert pid == child.pid
        return dict(navigation_session_id=session, generated_monotonic_s=now[0], startup_ready=True,
            lifecycle_states={key:3 for key in NODES}, source_endpoints=dict(raw='11'*24, guarded='22'*24),
            parameter_values=copy.deepcopy(owner.parameter_expectations))
    def attach(log='nav.log'):
        return r.attach_mapping_navigation(directory=folder, localization=ctx, context_id=context_id,
            environment=ENV, log_path=tmp_path/log, zero_check=zero, ready_probe=probe, timeout_s=.2)
    def finish(process):
        finishes.append(process)
        if process is None:return dict(created=False,cleanup_verified=True)
        assert process is child
        child.code=0
        return dict(created=True,cleanup_verified=True,leader_exited=True,process_group_gone=True)
    owner = attach(); owner.finish = finish
    return parts, owner, child, calls, finishes, now, attach


def test_original_runtime_command_config_and_retirement(tmp_path, monkeypatch):
    monkeypatch.setenv('PYTHONPATH','/tmp/unrelated-overlay')
    parts,o,p,calls,finishes,now,attach = make_navigation(tmp_path)
    r,component,mapper,ctx,coord,context_id,folder = parts
    assert calls == []
    with pytest.raises(AuthorityError,match='UNRESOLVED'):attach('other.log')
    value = r.prepare_navigation()
    assert value['state']=='PREPARED' and value['working'] is False
    assert value['runtime_parameters_verified'] and not value['final_output_owned']
    assert not value['publisher_pid_binding_verified']
    assert not value['motion_authorized'] and not (folder/'managed_execution.json').exists()
    args,kw=calls[0]; argv=args[0]
    assert argv[:4]==['/usr/bin/python3','-s','/opt/ros/humble/bin/ros2','launch']
    assert argv[4]==str(tmp_path/'install'/LAUNCH)
    assert argv[5:7]==['control_backend:=lease_source_v1','enable_motion:=false']
    assert argv[7]=='params_file:='+str(o.config_path)
    assert kw['start_new_session'] and kw['close_fds'] and kw['stdin']==subprocess.DEVNULL
    assert kw['env']['ROS_DOMAIN_ID']=='146' and kw['env']['ROS_LOCALHOST_ONLY']=='1'
    assert '/tmp/unrelated-overlay' not in kw['env']['PYTHONPATH']
    assert kw['env']['PYTHONNOUSERSITE']=='1' and kw['env']['PYTHONDONTWRITEBYTECODE']=='1'
    assert kw['env']['FASTRTPS_DEFAULT_PROFILES_FILE']==str(tmp_path/'install'/PROFILE)
    assert o.config_path.read_bytes()==(folder/'nav2.yaml').read_bytes()
    assert o.config_path.stat().st_mode&0o777==0o400
    assert watched_name(argv)=='rosdemo_navigation/navigation.launch.py'
    ctx.observe_map_revision('cd'*32)
    assert o.verify_current()['working'] is False
    # A later task-file edit must not alter the private configuration.
    (folder/'nav2.yaml').write_text('changed')
    assert o.config_path.read_bytes()!=b'changed'
    with pytest.raises(AuthorityError,match='ALREADY_ATTEMPTED'):r.prepare_navigation()
    with pytest.raises(RuntimeError):r.switch('standby')
    with pytest.raises(RuntimeError):r.close()
    with pytest.raises(AuthorityError,match='NAVIGATION_HANDOFF'):
        r.finish_mapping(mapper.ticket, lambda _: pytest.fail('retire before navigation cleanup'))
    polls=p.polls; r.status(); assert p.polls==polls
    assert r.finish_navigation()['scope']=='registered_navigation_launch_group_only'
    assert r.finish_navigation()['cleanup_verified'] and finishes==[p]
    assert o.stream is None and o.config_path.exists()
    coord.retire_mapping('request',mapper.ticket['change_id'])
    r.close()


@pytest.mark.parametrize('change', ['zero_bool','zero_false','zero_stale','zero_future','probe_bool',
    'probe_false','probe_stale','probe_future','probe_node_missing','probe_state_bool','probe_endpoint',
    'same_endpoint','context','exit','clock','timeout','cancel','probe_exception','parameters','missing_parameters'])
def test_failed_observation_never_prepares_or_retries(tmp_path, change):
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path); r=parts[0]
    zero,probe=o.zero,o.probe
    if change.startswith('zero'):
        def changed(session):
            v=zero(session)
            if change=='zero_bool':return True
            if change=='zero_false':v['wheels_stopped']=False
            if change=='zero_stale':v['generated_monotonic_s']-=.01
            if change=='zero_future':v['generated_monotonic_s']+=.01
            return v
        o.zero=changed
    else:
        def changed(session,pid):
            v=probe(session,pid)
            if change=='probe_bool':return True
            if change=='probe_false':v['startup_ready']=False
            if change=='probe_stale':v['generated_monotonic_s']-=.01
            if change=='probe_future':v['generated_monotonic_s']+=.01
            if change=='probe_node_missing':del v['lifecycle_states']['controller_server']
            if change=='probe_state_bool':v['lifecycle_states']['controller_server']=True
            if change=='probe_endpoint':v['source_endpoints']['raw']='0'*48
            if change=='same_endpoint':v['source_endpoints']['raw']=v['source_endpoints']['guarded']
            if change=='context':parts[3].begin_change('initial_pose')
            if change=='exit':p.code=1
            if change=='clock':now[0]-=1
            if change=='timeout':now[0]+=.3
            if change=='cancel':r.cancel_navigation()
            if change=='probe_exception':raise OSError('probe failed')
            if change=='parameters':v['parameter_values']['velocity_smoother']['max_velocity']=[.9,0.,.4]
            if change=='missing_parameters':del v['parameter_values']
            return v
        o.probe=changed
    with pytest.raises((AuthorityError,ValueError,OSError)):r.prepare_navigation()
    assert o.snapshot()['state']=='FAULT' and o.snapshot()['unresolved']
    with pytest.raises(AuthorityError,match='ALREADY_ATTEMPTED'):r.prepare_navigation()
    assert len(calls)==(0 if change.startswith('zero') else 1)
    o.zero=zero;now[0]=11.
    assert r.finish_navigation()['cleanup_verified']
    if change=='context':
        with pytest.raises(AuthorityError,match='IDENTITY_MISMATCH'):parts[2].close()
        parts[1].stream.close()  # Old mapper cannot invalidate a new epoch.
    else:parts[2].close()


@pytest.mark.parametrize('change', ['endpoints','dead','epoch','unavailable','cancel'])
def test_prepared_session_requires_fresh_original_observations(tmp_path, change):
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path); r=parts[0]; r.prepare_navigation()
    original=o.probe
    def probe(session,pid):
        value=original(session,pid)
        if change=='endpoints':value['source_endpoints']['raw']='33'*24
        if change=='unavailable':return None
        return value
    o.probe=probe
    if change=='dead':p.code=1
    if change=='epoch':parts[3].begin_change('mode_change')
    if change=='cancel':r.cancel_navigation()
    with pytest.raises(AuthorityError):o.verify_current()
    assert o.snapshot()['state']=='FAULT'
    # Cleanup must still work after localization invalidation.
    r.finish_navigation()
    if change=='epoch':
        with pytest.raises(AuthorityError,match='IDENTITY_MISMATCH'):parts[2].close()
        parts[1].stream.close()
    else:parts[2].close()


@pytest.mark.parametrize('where',['spawn','probe'])
def test_slow_call_cancellation_keeps_late_original_handle(tmp_path,where):
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path);r=parts[0];o.timeout=3.
    entered,release=threading.Event(),threading.Event();errors=[]
    original=getattr(o,where)
    def slow(*args,**kwargs):
        entered.set();assert release.wait(2)
        return original(*args,**kwargs)
    setattr(o,where,slow)
    def work():
        try:r.prepare_navigation()
        except BaseException as exc:errors.append(exc)
    worker=threading.Thread(target=work);worker.start()
    try:
        assert entered.wait(2)
        assert r.cancel_startup() is True
        assert o.snapshot()['cancellation_requested']
        with pytest.raises(AuthorityError):r.finish_navigation()
        with pytest.raises(AuthorityError,match='STILL_WORKING'):o.close()
    finally:release.set();worker.join(3)
    assert not worker.is_alive() and len(errors)==1
    assert o.process is p and o.snapshot()['spawn_returned']
    r.finish_navigation();assert finishes==[p];parts[2].close()


def test_spawn_exception_retains_uncertainty_without_retry_or_false_cleanup(tmp_path):
    parts,o,p,calls,finishes,now,attach=make_navigation(tmp_path);r=parts[0]
    def uncertain(*args,**kwargs):raise OSError('cannot prove no child was created')
    o.spawn=uncertain
    with pytest.raises(OSError):r.prepare_navigation()
    with pytest.raises(AuthorityError,match='SPAWN_UNCERTAIN'):r.finish_navigation()
    with pytest.raises(AuthorityError,match='UNRESOLVED'):attach('new.log')
    with pytest.raises(RuntimeError):r.close()
    assert finishes==[] and o.snapshot()['unresolved']
    o.stream.close();parts[1].stream.close()  # Test-only descriptors, no child exists.


def test_cleanup_failure_preserves_original_handle_until_explicit_retry(tmp_path):
    parts,o,p,calls,finishes,now,attach=make_navigation(tmp_path);r=parts[0];r.prepare_navigation()
    finish=o.finish
    o.finish=lambda process:dict(created=True,cleanup_verified=False,leader_exited=True,process_group_gone=False)
    with pytest.raises(AuthorityError,match='CLEANUP_UNCONFIRMED'):r.finish_navigation()
    assert o.process is p and o.stream is not None and o.snapshot()['unresolved']
    with pytest.raises(AuthorityError,match='UNRESOLVED'):attach('new.log')
    o.finish=finish;r.finish_navigation()
    fresh=attach('new.log');assert fresh.session!=o.session and fresh.process is None
    fresh.finish=lambda p:dict(created=False,cleanup_verified=True)
    r.finish_navigation();parts[2].close()


@pytest.mark.parametrize('change',['missing','bool_version','numeric_false','duplicate','different_output'])
def test_missing_or_ambiguous_installed_capability_rejects_before_launch(tmp_path,change):
    def edit(root):
        if change=='missing':(root/MARKER).unlink();return
        v=dict(CAPABILITY)
        if change=='bool_version':v['schema_version']=True
        if change=='numeric_false':v['final_output_owned']=0
        if change=='different_output':v['scan_output']='/cmd_vel'
        text=json.dumps(v)
        if change=='duplicate':text=text[:-1]+',"schema_version":1}'
        (root/MARKER).write_text(text)
    with pytest.raises(ValueError):make_navigation(tmp_path,edit)
    assert not (tmp_path/'nav.log').exists()


def test_existing_files_are_never_overwritten(tmp_path):
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path);r=parts[0]
    o.config_path.write_bytes(b'original evidence')
    with pytest.raises(FileExistsError):r.prepare_navigation()
    assert o.config_path.read_bytes()==b'original evidence' and not calls
    r.finish_navigation();parts[2].close()


def test_unrelated_navigation_is_not_hidden_by_original_owner(tmp_path):
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path);r=parts[0]
    r.scan=lambda:[dict(pid=123,group=123,name='nav2_managed_container')]
    with pytest.raises(AuthorityError,match='EXTERNAL_STACK'):r.prepare_navigation()
    assert not calls
    r.finish_navigation();parts[2].close()


def test_retirement_write_failure_blocks_next_session_and_mapping_until_retry(tmp_path,monkeypatch):
    import runtime.manager as manager_module
    parts,o,p,calls,finishes,now,attach=make_navigation(tmp_path);r=parts[0];r.prepare_navigation()
    real_write=manager_module.write_json
    def fail(*args):raise OSError('retirement fsync failed')
    monkeypatch.setattr(manager_module,'write_json',fail)
    with pytest.raises(OSError,match='fsync'):r.finish_navigation()
    assert o.snapshot()['state']=='CLOSED' and finishes==[p]
    assert r.status()['navigation_handoff_pending']
    with pytest.raises(AuthorityError,match='UNRESOLVED'):attach('later.log')
    with pytest.raises(RuntimeError):r.switch('standby')
    with pytest.raises(RuntimeError):r.close()
    with pytest.raises(AuthorityError,match='NAVIGATION_HANDOFF'):
        r.finish_mapping(parts[2].ticket,lambda _:pytest.fail('no premature retirement'))
    monkeypatch.setattr(manager_module,'write_json',real_write)
    r.finish_navigation()
    record=json.loads((r.root/('navigation_retirement_'+o.session+'.json')).read_text())
    assert record['cleanup']['process_group_gone'] and record['snapshot']['registered_process_id']==p.pid
    assert finishes==[p] and not r.status()['navigation_handoff_pending']
    fresh=attach('later.log');fresh.finish=lambda p:dict(created=False,cleanup_verified=True)
    assert r.navigation_retirement is None
    r.finish_navigation();parts[2].close()


def test_expired_display_does_not_renew_parameter_verification(tmp_path):
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path);r=parts[0];r.prepare_navigation()
    assert o.snapshot()['runtime_parameters_verified']
    now[0]+=.6
    polls=p.polls
    assert not r.status()['navigation_session']['runtime_parameters_verified']
    assert p.polls==polls
    r.finish_navigation();parts[2].close()


def test_one_inert_real_child_is_reaped_by_original_handle(tmp_path):
    from tasks.mapping_process import finish_mapping_child
    parts,o,p,calls,finishes,now,_=make_navigation(tmp_path);r=parts[0]
    def spawn(argv,**kw):
        # Deliberately replace ROS launcher with an inert Python sleeper.
        child=subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(30)'],**kw)
        p.pid=child.pid
        return child
    o.spawn=spawn;o.finish=finish_mapping_child
    try:
        r.prepare_navigation()
        assert o.process.poll() is None
    finally:
        result=r.finish_navigation();parts[2].close()
    assert result['process_group_gone'] and result['leader_exited'] and o.process.poll() is not None


@pytest.mark.parametrize('args,expected',[
    (['env'],None),(['python3','-s'],None),(['python3','-c','navigation.launch.py'],None),
    (['python3','-s','/opt/ros/humble/bin/ros2','launch','/fixed/navigation.launch.py'],
     'rosdemo_navigation/navigation.launch.py'),
    (['env','python3.10','-B','-s','/opt/ros/humble/bin/ros2','launch','rosdemo_navigation','navigation.launch.py'],
     'rosdemo_navigation/navigation.launch.py')])
def test_discovery_understands_fixed_python_flags_only(args,expected):
    assert watched_name(args)==expected
