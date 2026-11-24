"""No ROS node or subprocess: check the configuration/execution boundary."""
import copy
import json
import os
from pathlib import Path
import sys

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping import session_plan as plan

PKG = Path(__file__).resolve().parents[1]
EXPLORATION = PKG.parent / 'rosdemo_exploration'


@pytest.fixture
def inputs():
    return dict(room_config=yaml.safe_load((PKG/'config/room.yaml').read_text()),
                mapper_config=yaml.safe_load((EXPLORATION/'config/mapper_exploration.yaml').read_text()),
                nav_config=yaml.safe_load((EXPLORATION/'config/nav2_exploration.yaml').read_text()))


def make(folder, inputs, **options):
    return plan.build_session_plan(plan.SessionOptions(**options), folder=folder, **inputs)


def test_preparation_has_no_writes_or_environment_changes_and_copies_inputs(tmp_path, inputs, monkeypatch):
    import subprocess
    def forbidden(*args, **kwargs):
        pytest.fail('configuration preparation attempted to launch a process')
    monkeypatch.setattr(subprocess, 'Popen', forbidden)
    before = copy.deepcopy(inputs)
    environment = dict(os.environ)
    folder = tmp_path/'prepared'
    files = make(folder, inputs, forward=6., left=1., right=9.)
    assert not folder.exists() and dict(os.environ) == environment and inputs == before
    metadata = json.loads(files['session.json'])
    assert metadata['starts_paused'] and not metadata['autostart'] and not metadata['real_output']
    assert metadata['rectangle'] == [0., 6., -9., 1.]
    assert metadata['bounds'] == [-1., 7., -10., 2.]
    assert yaml.safe_load(files['mapper.yaml'])['slam_toolbox']['ros__parameters']['mode'] == 'mapping'
    nav = yaml.safe_load(files['nav2.yaml'])
    assert nav['collision_monitor'] == before['nav_config']['collision_monitor']
    assert nav['velocity_smoother']['ros__parameters']['max_velocity'][0::2] == [.15, .40]
    inputs['room_config']['rectangle'][0] = -99
    assert json.loads(files['session.json'])['rectangle'][0] == 0.


@pytest.mark.parametrize('options', [dict(minutes=True), dict(minutes=float('nan')),
    dict(left=False, forward=6., right=9.), dict(bounds=[]), dict(real=1),
    dict(mode=''), dict(forward=6.), dict(op='prepare'), dict(return_to_start=1)])
def test_invalid_plan_never_allocates_session(tmp_path, inputs, options):
    folder = tmp_path/'invalid'
    with pytest.raises(ValueError):
        make(folder, inputs, **options)
    assert not folder.exists()


def test_invalid_resume_never_allocates_session(tmp_path, inputs):
    folder = tmp_path/'invalid'
    with pytest.raises(ValueError, match='require --resume'):
        make(folder, inputs, initial_pose=[0., 0., 0.])
    assert not folder.exists()


def test_manifest_roundtrip_and_existing_session_preserved(tmp_path, inputs):
    folder = tmp_path/'session'
    files = make(folder, inputs)
    metadata = plan.publish_session_plan(folder, files)
    loaded, snapshot = plan.load_session_plan(folder)
    assert loaded == metadata and snapshot == files
    with pytest.raises(RuntimeError, match='already exists'):
        plan.publish_session_plan(folder, files)
    assert plan.load_session_plan(folder)[1] == files


@pytest.mark.parametrize('name', sorted(plan.ARTIFACT_NAMES - {'session.json'}))
def test_modified_input_refused_even_when_legacy_allowed(tmp_path, inputs, name):
    folder = tmp_path/'session'
    plan.publish_session_plan(folder, make(folder, inputs))
    (folder/name).write_bytes(b'changed')
    with pytest.raises(ValueError, match='digest mismatch'):
        plan.load_session_plan(folder, allow_legacy=True)


def test_plan_modified_before_write_does_not_create_directory(tmp_path, inputs):
    folder = tmp_path/'session'
    files = make(folder, inputs)
    files['mapper.yaml'] += b'changed'
    with pytest.raises(ValueError, match='digest mismatch'):
        plan.publish_session_plan(folder, files)
    assert not folder.exists()


def test_no_session_marker_published_when_write_fails(tmp_path, inputs, monkeypatch):
    folder = tmp_path/'partial'
    files = make(folder, inputs)
    real_open = os.open
    def fail(name, *args, **kwargs):
        if name == 'nav2.yaml':
            raise OSError('simulated storage failure')
        return real_open(name, *args, **kwargs)
    monkeypatch.setattr(plan.os, 'open', fail)
    with pytest.raises(OSError, match='storage failure'):
        plan.publish_session_plan(folder, files)
    assert folder.is_dir() and not (folder/'session.json').exists()
    with pytest.raises(FileNotFoundError):
        plan.load_session_plan(folder, allow_legacy=True)
    with pytest.raises(RuntimeError, match='already exists'):
        plan.publish_session_plan(folder, files)


def test_directory_mismatch_and_symbolic_link_refused(tmp_path, inputs):
    folder = tmp_path/'session'
    files = make(folder, inputs)
    with pytest.raises(ValueError, match='directory mismatch'):
        plan.publish_session_plan(tmp_path/'different', files)
    plan.publish_session_plan(folder, files)
    target = tmp_path/'outside.yaml'
    target.write_bytes(files['room.yaml'])
    (folder/'room.yaml').unlink()
    (folder/'room.yaml').symlink_to(target)
    with pytest.raises(OSError):
        plan.load_session_plan(folder)
    assert target.read_bytes() == files['room.yaml']


def test_explicit_legacy_only_and_partial_manifest_is_not_legacy(tmp_path):
    folder = tmp_path/'old'; folder.mkdir()
    (folder/'room.yaml').write_text('mode: room\n')
    (folder/'session.json').write_text('{"autostart": false}')
    assert plan.load_session_plan(folder, allow_legacy=True)[0] == {'autostart': False}
    with pytest.raises((ValueError, FileNotFoundError)):
        plan.load_session_plan(folder)
    (folder/'session.json').write_text('{"artifact_schema_version": 1}')
    with pytest.raises((ValueError, FileNotFoundError)):
        plan.load_session_plan(folder, allow_legacy=True)


@pytest.mark.parametrize('name', ['../escape', '', 'x/y', 'x'*81, '/tmp/absolute'])
def test_session_name_cannot_change_output_root(tmp_path, name):
    with pytest.raises(ValueError):
        plan.session_directory(tmp_path, name)
