"""Original Runtime/context/session pairing; fake process, no ROS or devices."""
import copy
import hashlib
from pathlib import Path
import sys
import threading

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
for path in ('tools', 'src/rosdemo_auto_mapping', 'src/rosdemo_localization_context'):
    sys.path.insert(0, str(ROOT / path))
from framework.authority_protocol import AuthorityError
from framework.localization_epoch import LocalizationContextAuthority
from runtime.manager import Runtime
from runtime.mapping_component import PARAMETERS, TASK_EXECUTABLE
from rosdemo_auto_mapping.session_plan import SessionOptions, build_session_plan, publish_session_plan
from rosdemo_localization_context.coordinator import LocalizationChangeCoordinator
from test_mapping_component import install, ENV, zero
from test_mapping_preparation import Child


def assembled(tmp_path, options=None, room_edit=None, install_edit=None, extra_packages=()):
    def task(root):
        path = root / TASK_EXECUTABLE
        path.parent.mkdir(parents=True)
        path.write_text('#!/bin/false\n'); path.chmod(0o500)
        if install_edit: install_edit(root)
    root, manifest = install(tmp_path, task, extra_packages=extra_packages)
    child = Child()
    runtime = Runtime(tmp_path/'runtime', 'unused', lambda *_: pytest.fail('legacy probe'),
                      spawn=lambda *a, **kw: child, scan=lambda: [], clock=lambda: 10.)
    ctx = LocalizationContextAuthority('boot', revoke=lambda _: None)
    component = runtime.attach_installed_mapping(manifest, environment=ENV, log_path=tmp_path/'mapper.log',
        boot_id='boot', ready_probe=lambda *_: True, zero_supplier=zero, invalidate_context=ctx.invalidate_mapping)
    def finish(process):
        assert process is child
        child.code = 0
        return dict(created=True, cleanup_verified=True, leader_exited=True, process_group_gone=True)
    component.finish = finish
    owner = runtime.mapping_preparation
    def observe(startup):
        return dict(schema_version=1, change_id=startup['change_id'], boot_id='boot',
            session_id=startup['session_id'], publisher_session=dict(node='/slam_toolbox',
            map_gid='11'*24, tf_gid='22'*24), map_frame='map', base_frame='base_footprint',
            map_revision='ab'*32, map_generated_monotonic_s=10., tf_generated_monotonic_s=10.,
            generated_monotonic_s=10., departure_pose=[.43,-.2,.1], zero=zero(owner.ticket))
    coordinator = LocalizationChangeCoordinator(ctx, stop_evidence=zero,
        apply_native=lambda *_: pytest.fail('no saved graph'), mode='mapping',
        prepare_mapping=runtime.prepare_mapping, observe_mapping=observe,
        mapping_confirmation=runtime.mapping_confirmation, mapping_admission=runtime.mapping_admission,
        reserve_mapping=runtime.reserve_mapping, finish_mapping=runtime.finish_mapping, clock=lambda: 10.)
    row = coordinator.initialize_mapping(request_id='request')
    confirmed = coordinator.confirm_mapping('request',row['ticket']['change_id'],alignment_confirmed=True)
    folder = tmp_path/'task'
    room = yaml.safe_load((ROOT/'src/rosdemo_auto_mapping/config/room.yaml').read_bytes())
    if room_edit: room.update(room_edit)
    files = build_session_plan(options or SessionOptions(real=True), folder=folder, room_config=room,
        mapper_config=yaml.safe_load((root/PARAMETERS).read_bytes()),
        nav_config=yaml.safe_load((ROOT/'src/rosdemo_exploration/config/nav2_exploration.yaml').read_bytes()))
    publish_session_plan(folder, files)
    return runtime, component, owner, ctx, coordinator, confirmed['context']['context_id'], folder


def evidence(parts):
    r, component, owner, ctx, coordinator, context_id, folder = parts
    return r.mapping_task_evidence(folder, localization=ctx, context_id=context_id)


def test_actual_original_owners_bind_files_without_granting_navigation(tmp_path):
    parts = assembled(tmp_path)
    r, component, owner, ctx, coordinator, context_id, folder = parts
    value = evidence(parts)
    assert value['registered_process_id'] == owner.process.pid
    assert value['execution_artifact']['mapping_session_id'] == owner.session
    assert value['execution_artifact']['session_sha256'] == hashlib.sha256((folder/'session.json').read_bytes()).hexdigest()
    assert value['task_executable']['executable'] == str(tmp_path/'install'/TASK_EXECUTABLE)
    assert value['localization_context'] == ctx.require(context_id)
    assert value['mapper_effective_parameters_sha256'] == component.attestation['effective_parameters_sha256']
    assert value['navigation_parameters_sha256'] == hashlib.sha256((folder/'nav2.yaml').read_bytes()).hexdigest()
    assert value['navigation_loaded_verified'] is False and value['motion_authorized'] is False
    assert value['task_executable']['process_loaded_verified'] is False
    assert not (folder/'managed_execution.json').exists()  # Does not claim/start a task.
    assert not (folder/'result.json').exists()
    value['localization_context']['departure_pose'][0] = 999
    assert ctx.require(context_id)['departure_pose'][0] == .43
    owner.close()


@pytest.mark.parametrize('change', ['cancel', 'exit', 'closed', 'epoch', 'session', 'boot',
    'owner_handle', 'component_session', 'missing_component', 'untrusted_context', 'executable', 'files'])
def test_old_or_changed_evidence_cannot_bind(tmp_path, change):
    parts = assembled(tmp_path)
    r, component, owner, ctx, coordinator, context_id, folder = parts
    if change == 'cancel': owner.cancel()
    elif change == 'exit': owner.process.code = 1
    elif change == 'closed': owner.close()
    elif change == 'epoch': ctx.begin_change('initial_pose')
    elif change == 'session': ctx.context['mapping_session_id'] = 'other-session'
    elif change == 'boot': ctx.context['boot_id'] = 'other-boot'
    elif change == 'owner_handle': component.process = Child()  # Same PID is insufficient.
    elif change == 'component_session': component.session = 'other-session'
    elif change == 'missing_component': r.mapping_component = None
    elif change == 'untrusted_context': parts = (*parts[:3], object(), *parts[4:])
    elif change == 'executable':
        path = tmp_path/'install'/TASK_EXECUTABLE
        path.chmod(0o700); path.write_text('changed')
    elif change == 'files': (folder/'nav2.yaml').write_text('changed')
    with pytest.raises((AuthorityError, ValueError)): evidence(parts)
    assert not (folder/'managed_execution.json').exists()
    if component.stream: component.stream.close()


@pytest.mark.parametrize('options,room_edit', [
    (SessionOptions(real=False), None), (SessionOptions(real=True, autostart=True), None),
    (SessionOptions(real=True), dict(stationary_mapping_hz=.5)),
])
def test_reject_preview_autostart_or_actual_mapper_config_mismatch(tmp_path, options, room_edit):
    parts = assembled(tmp_path, options, room_edit)
    try:
        with pytest.raises((AuthorityError, ValueError)): evidence(parts)
    finally: parts[2].close()


@pytest.mark.parametrize('change', ['cancel', 'retire', 'epoch', 'exit', 'revision', 'publisher'])
def test_slow_inventory_does_not_block_cancel_and_rechecks_context(tmp_path, change):
    parts = assembled(tmp_path)
    r, component, owner, ctx, coordinator, context_id, folder = parts
    entered, release = threading.Event(), threading.Event()
    original = component.task_session_evidence
    results, errors = [], []
    def slow(*args):
        value = original(*args)
        entered.set(); assert release.wait(3)
        return value
    component.task_session_evidence = slow
    def run():
        try: results.append(evidence(parts))
        except BaseException as exc: errors.append(exc)
    worker = threading.Thread(target=run); worker.start()
    try:
        assert entered.wait(2)
        if change == 'cancel': r.cancel_mapping_preparation()
        elif change == 'retire': coordinator.retire_mapping('request', owner.ticket['change_id'])
        elif change == 'epoch': ctx.begin_change('mode_change')
        elif change == 'exit': owner.process.code = 1
        elif change == 'revision': ctx.observe_map_revision('cd'*32)
        else: ctx.context['publisher_session']['map_gid'] = '55'*24
    finally:
        release.set(); worker.join(3)
        if component.stream: component.stream.close()
    assert not worker.is_alive()
    if change == 'revision':
        assert not errors and results[0]['localization_context']['map_revision'] == 'cd'*32
    else:
        assert not results and len(errors) == 1 and isinstance(errors[0], AuthorityError)


def test_plain_owner_cannot_masquerade_as_the_installed_component(tmp_path):
    parts = assembled(tmp_path)
    r, component, owner, ctx, coordinator, context_id, folder = parts
    other = copy.copy(owner)
    other.spawn = lambda session: owner.process
    with pytest.raises(ValueError, match='original installed'):
        Runtime._mapping_component_owner(other, component)
    owner.close()


def test_retired_component_is_not_retained_when_replacing_plain_owner(tmp_path):
    from test_mapping_retirement import replacement
    parts = assembled(tmp_path)
    r, component, owner, ctx, coordinator, context_id, folder = parts
    ticket = copy.deepcopy(owner.ticket)
    coordinator.retire_mapping('request', ticket['change_id'])
    r.replace_mapping_preparation(replacement(owner, ctx), previous_ticket=ticket)
    assert r.mapping_component is None
    with pytest.raises(AuthorityError, match='COMPONENT_UNAVAILABLE'): evidence(parts)
