"""Fixed component assembly; fake ports and one inert child, no ROS/devices."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import threading

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'src/rosdemo_localization_context'))
from framework.authority_protocol import AuthorityError
from framework.installed_release import attest_install
from runtime.mapping_component import (InstalledMappingComponent, EXECUTABLE, PARAMETERS, PATCH,
                                       fresh_parameters, fixed_environment, ROOM_OVERRIDES)
from runtime.manager import Runtime
from test_mapping_preparation import TICKET


ENV = dict(ROS_DOMAIN_ID='146', ROS_LOCALHOST_ONLY='1', RMW_IMPLEMENTATION='rmw_fastrtps_cpp')


def install(tmp_path, edit=None, extra_packages=()):
    root = tmp_path / 'install'
    packages = ['slam_toolbox', 'rosdemo_exploration', *extra_packages]
    for package in packages:
        marker = root / package / 'share/ament_index/resource_index/packages' / package
        marker.parent.mkdir(parents=True); marker.touch()
    exe = root / EXECUTABLE; exe.parent.mkdir(parents=True)
    # Test executable is deliberately NOT SLAM. It ignores all ROS arguments.
    exe.write_text('#!/usr/bin/python3\nimport time\ntime.sleep(30)\n')
    exe.chmod(0o500)
    for relative, source in ((PARAMETERS, 'src/rosdemo_exploration/config/mapper_exploration.yaml'),
                             (PATCH, 'src/slam_toolbox/rosdemo_runtime_patch.json')):
        path = root / relative; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / source).read_bytes())
    if edit: edit(root)
    manifest = attest_install(root, source_release_id='fixture-release',
                              expected_packages=packages)
    return root, manifest


def component(tmp_path, **kwargs):
    root, manifest = install(tmp_path)
    return root, InstalledMappingComponent(manifest, environment=ENV,
                                           log_path=tmp_path / 'mapper.log', **kwargs)


def zero(ticket):
    return dict(schema_version=1, change_id=ticket['change_id'], boot_id='boot',
                authority_generation='authority', generated_monotonic_s=10., final_output_zero=True,
                nonzero_authorized=False, stopped_verified=True, producer_quiescent=True)


def test_real_runtime_owns_fixed_inert_child_and_reaps_only_once(tmp_path, monkeypatch):
    root, manifest = install(tmp_path)
    calls = []
    def spawn(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.Popen(args, **kwargs)
    monkeypatch.setenv('ROS_ARGS', '-r /scan:=/bogus')
    runtime = Runtime(tmp_path / 'runtime', 'unused', lambda *_: pytest.fail('legacy probe'),
                      spawn=spawn, scan=lambda: [], clock=lambda: 10.)
    adapter = runtime.attach_installed_mapping(manifest, environment=ENV, log_path=tmp_path / 'mapper.log',
        boot_id='boot', ready_probe=lambda *_: True, zero_supplier=zero, invalidate_context=lambda _: True)
    owner = runtime.mapping_preparation
    assert calls == [] and owner.snapshot()['state'] == 'EMPTY'
    try:
        receipt = runtime.prepare_mapping(TICKET)
        assert receipt['zero_only'] is True and adapter.process is owner.process
        assert len(calls) == 1
        args, options = calls[0]
        assert args[0] == str(root / EXECUTABLE)
        assert options['env'] == ENV and options['start_new_session'] is True
        assert options['close_fds'] is True and options['stdin'] == subprocess.DEVNULL
        assert '--params-file' in args and '__node:=slam_toolbox' in args and '__ns:=/' in args
        assert not any('cmd_vel' in arg or arg in ('bash', 'ros2', 'launch') for arg in args)
        assert sum(':=/foundation/native_mapping/session_' in arg for arg in args) == 4
        assert '/initialpose:=/foundation/native_mapping/' in ' '.join(args)
        for key, value in ROOM_OVERRIDES:
            assert key + ':=' + json.dumps(value) in args
        assert adapter.snapshot()['motion_authorized'] is False
        assert adapter.snapshot()['attestation']['process_loaded_verified'] is False
        with pytest.raises(AuthorityError): adapter.spawn_paused(owner.session)
        with pytest.raises(AuthorityError, match='PROCESS_MISMATCH'): adapter.finish_owned(object())
    finally:
        result = owner.close()
    assert result['cleanup_verified'] is True and result['process_group_gone'] is True
    assert owner.close() == result and adapter.stream is None
    assert len(calls) == 1


@pytest.mark.parametrize('change', ['mode', 'clock', 'scan', 'interactive', 'old_graph', 'old_pose', 'dock',
                                  'wildcard', 'duplicate', 'features', 'binary', 'missing_config'])
def test_bad_install_never_spawns(tmp_path, change):
    root, manifest = install(tmp_path)
    path = root / PARAMETERS
    params = yaml.safe_load(path.read_text()); values = params['slam_toolbox']['ros__parameters']
    if change == 'mode': values['mode'] = 'localization'
    elif change == 'clock': values['use_sim_time'] = 0
    elif change == 'scan': values['scan_topic'] = '/different_scan'
    elif change == 'interactive': values['enable_interactive_mode'] = True
    elif change == 'old_graph': values['map_file_name'] = ''
    elif change == 'old_pose': values['map_start_pose'] = [0., 0., 0.]
    elif change == 'dock': values['map_start_at_dock'] = False
    elif change == 'wildcard': params['/**'] = dict(ros__parameters=dict(mode='localization'))
    path.write_text(yaml.safe_dump(params))
    if change == 'duplicate': path.write_text(path.read_text() + 'slam_toolbox: {}\n')
    if change == 'features': (root / PATCH).write_text(json.dumps(dict(features=[])))
    if change == 'binary': (root / EXECUTABLE).chmod(0o400)
    if change == 'missing_config': path.unlink()
    # Even a freshly attested tree with unsupported settings must be rejected.
    manifest = attest_install(root, source_release_id='fixture-release',
                              expected_packages=['slam_toolbox', 'rosdemo_exploration'])
    with pytest.raises(ValueError):
        InstalledMappingComponent(manifest, environment=ENV, log_path=tmp_path / 'mapper.log',
                                  spawn=lambda *a, **kw: pytest.fail('no spawn'))
    assert not (tmp_path / 'mapper.log').exists()


@pytest.mark.parametrize('relative', [EXECUTABLE, PARAMETERS, PATCH])
def test_mutation_after_construction_is_rejected_before_spawn(tmp_path, relative):
    root, adapter = component(tmp_path, spawn=lambda *a, **kw: pytest.fail('no spawn'))
    path = root / relative; path.chmod(0o700); path.write_text('changed')
    with pytest.raises(ValueError): adapter.spawn_paused('session')
    with pytest.raises(AuthorityError, match='ALREADY_ATTEMPTED'): adapter.spawn_paused('session')
    assert adapter.process is None and not (tmp_path / 'mapper.log').exists()


@pytest.mark.parametrize('extra', [dict(LD_PRELOAD='/tmp/test.so'), dict(ROS_ARGS='--remap /scan:=/bad'),
    dict(PYTHONPATH='/tmp'), dict(ROS_NAMESPACE='/other'), dict(ROS_DOMAIN_ID='-1'),
    dict(ROS_DOMAIN_ID='233'), dict(ROS_DOMAIN_ID='１'), dict(ROS_LOCALHOST_ONLY='yes'),
    dict(RMW_IMPLEMENTATION='other'), dict(HOME='x\0y')])
def test_environment_is_explicit_and_cannot_add_ambient_hooks(extra):
    with pytest.raises(ValueError): fixed_environment(dict(ENV, **extra))


def test_mutating_caller_inputs_does_not_change_the_fixed_component(tmp_path):
    root, manifest = install(tmp_path); env = dict(ENV)
    adapter = InstalledMappingComponent(manifest, environment=env, log_path=tmp_path / 'mapper.log')
    manifest['install_prefix'] = '/tmp/other'; env['ROS_DOMAIN_ID'] = '0'
    assert adapter.manifest['install_prefix'] == str(root) and adapter.environment['ROS_DOMAIN_ID'] == '146'


def test_existing_log_is_preserved_and_spawn_is_never_retried(tmp_path):
    _, adapter = component(tmp_path, spawn=lambda *a, **kw: pytest.fail('no spawn'))
    adapter.log_path.write_text('previous evidence')
    with pytest.raises(FileExistsError): adapter.spawn_paused('session')
    assert adapter.log_path.read_text() == 'previous evidence'
    with pytest.raises(AuthorityError): adapter.spawn_paused('session')


def test_late_return_after_cancel_preserves_original_handle_for_owner_cleanup(tmp_path):
    entered, release = threading.Event(), threading.Event()
    child = type('Child', (), dict(pid=123456, poll=lambda self: None))()
    def spawn(*args, **kwargs):
        entered.set(); assert release.wait(2); return child
    _, adapter = component(tmp_path, spawn=spawn,
        finish=lambda p: dict(created=True, cleanup_verified=True, leader_exited=True, process_group_gone=True))
    owner = adapter.preparation_owner(boot_id='boot', ready_probe=lambda *_: True, zero_supplier=zero,
                                    invalidate_context=lambda _: True, clock=lambda: 10.)
    errors = []
    def prepare():
        try: owner.prepare(TICKET)
        except Exception as error: errors.append(error)
    worker = threading.Thread(target=prepare); worker.start()
    try:
        assert entered.wait(1); owner.cancel()
        with pytest.raises(AuthorityError, match='STILL_WORKING'): owner.close()
    finally: release.set(); worker.join(2)
    assert not worker.is_alive() and errors and owner.process is child and adapter.process is child
    assert owner.close()['cleanup_verified'] and adapter.stream is None


def test_generated_room_plan_matches_effective_installed_mapper(tmp_path):
    sys.path.insert(0, str(ROOT / 'src/rosdemo_auto_mapping'))
    from rosdemo_auto_mapping.session_plan import SessionOptions, build_session_plan
    root, adapter = component(tmp_path, spawn=lambda *a, **kw: pytest.fail('configuration only'))
    def plan(hz):
        room = yaml.safe_load((ROOT / 'src/rosdemo_auto_mapping/config/room.yaml').read_text())
        room['stationary_mapping_hz'] = hz
        return build_session_plan(SessionOptions(forward=6., left=1., right=9.), folder=tmp_path/'session',
            room_config=room, mapper_config=yaml.safe_load((root / PARAMETERS).read_bytes()),
            nav_config=yaml.safe_load((ROOT / 'src/rosdemo_exploration/config/nav2_exploration.yaml').read_bytes()))
    files = plan(1.)
    assert adapter.verify_session_parameters(files['mapper.yaml']) == adapter.attestation['effective_parameters_sha256']
    # Installed input was never changed to manufacture compatibility.
    assert yaml.safe_load((root / PARAMETERS).read_bytes())['slam_toolbox']['ros__parameters']['minimum_travel_distance'] == .05
    with pytest.raises(AuthorityError, match='PARAMETERS_MISMATCH'):
        adapter.verify_session_parameters(plan(.5)['mapper.yaml'])
    assert not adapter.attempted and adapter.process is None and not adapter.log_path.exists()


@pytest.mark.parametrize('key,value', [('map_frame', 'other_map'), ('map_file_name', '/old_map'),
    ('minimum_travel_distance', .05), ('resolution', .1), ('restamp_tf', False)])
def test_unmatched_session_cannot_claim_installed_parameters(tmp_path, key, value):
    root, adapter = component(tmp_path)
    params = yaml.safe_load((root / PARAMETERS).read_bytes())
    params['slam_toolbox']['ros__parameters'].update(ROOM_OVERRIDES)
    params['slam_toolbox']['ros__parameters'][key] = value
    with pytest.raises((AuthorityError, ValueError)):
        adapter.verify_session_parameters(yaml.safe_dump(params).encode())
    assert not adapter.attempted
