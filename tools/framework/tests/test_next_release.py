import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.release_manifest import package_source, verify_tree, rollback_plan, LoadedComponents
from framework.authority_protocol import AuthorityError


def test_packaging_includes_untracked_and_detects_later_changes(tmp_path):
    source = tmp_path/'workspace'; source.mkdir()
    (source/'new.py').write_text('value=1\n')
    release = tmp_path/'release'
    manifest = package_source(source, release, ['new.py'])
    assert manifest['motion_enabled'] is False and manifest['installed_tree_digest'] is None
    assert verify_tree(release/'source', manifest['source_files'])['verified']
    (source/'new.py').write_text('value=2\n')
    assert (release/'source/new.py').read_text() == 'value=1\n'
    (release/'source/new.py').chmod(0o600); (release/'source/new.py').write_text('tampered')
    assert not verify_tree(release/'source', manifest['source_files'])['verified']
    with pytest.raises(ValueError): package_source(source, release, ['new.py'])


@pytest.mark.parametrize('name', ['../outside', '/absolute', '.env', 'logs/token', 'access_token'])
def test_packaging_rejects_unsafe_or_secret_paths(tmp_path, name):
    source = tmp_path/'source'; source.mkdir()
    with pytest.raises((ValueError, OSError)): package_source(source, tmp_path/'release', [name])


def test_symlink_input_not_frozen_as_false_regular_source(tmp_path):
    source = tmp_path/'source'; source.mkdir()
    (tmp_path/'outside').write_text('data'); (source/'x.py').symlink_to(tmp_path/'outside')
    with pytest.raises(ValueError): package_source(source, tmp_path/'release', ['x.py'])


def test_old_or_duplicate_loaded_component_blocked():
    registry = LoadedComponents({'schema_version': 1, 'release_id': 'release1'}, ['manager', 'guard'])
    with pytest.raises(AuthorityError): registry.register('guard', release_id='old', instance_id='i1', config_digest='cfg', attestation='launcher_attested')
    registry.register('guard', release_id='release1', instance_id='i1', config_digest='cfg', attestation='launcher_attested')
    with pytest.raises(AuthorityError): registry.register('guard', release_id='release1', instance_id='i2', config_digest='cfg', attestation='launcher_attested')
    assert not registry.readiness()['registered'] and not registry.readiness()['motion_authorized']


def test_rollback_requires_known_stop_and_schema_preserves_evidence():
    result = rollback_plan({'release_id':'new'}, {'release_id':'old','state_read_versions':[1]},
                           2, unresolved_tasks=True, stopped_verified=None)
    assert not result['can_prepare'] and not result['activated']
    assert result['preserve_request_tombstones'] and result['preserve_terminal_markers']


def test_large_realistic_source_manifest_is_not_subject_to_ipc_packet_limit(tmp_path):
    # A single invocation creates a >16 KiB source index, like the real workspace.
    source=tmp_path/'source';source.mkdir()
    names=[]
    for i in range(240):
        name='source_module_'+str(i)+'.py'
        (source/name).write_text('value='+str(i)+'\n');names.append(name)
    destination=tmp_path/'release'
    manifest=package_source(source,destination,names)
    import json
    assert len(json.dumps(manifest))>16384
    assert verify_tree(destination/'source',manifest['source_files'])['verified']
    registry=LoadedComponents(manifest,['manager'])
    assert registry.manifest['release_id']==manifest['release_id']
    from framework.authority_protocol import json_copy
    with pytest.raises(ValueError):json_copy(manifest)  # IPC bound remains strict.


def test_normal_python_import_cannot_add_bytecode_to_sealed_snapshot(tmp_path):
    import subprocess
    source=tmp_path/'mutable';source.mkdir();(source/'module.py').write_text('value=42\n')
    root=tmp_path/'release';package_source(source,root,['module.py'])
    assert not (root/'source').stat().st_mode&0o222
    result=subprocess.run([sys.executable,'-I','-c',
        'import sys;sys.dont_write_bytecode=False;sys.path.insert(0,'+repr(str(root/'source'))+
        ');import module;assert module.value==42'],capture_output=True,timeout=5)
    assert result.returncode==0,result.stderr.decode()
    assert not (root/'source/__pycache__').exists()
