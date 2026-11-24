from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.installed_release import attest_install,verify_install,attest_executable,save_manifest


def install(tmp_path):
    root=tmp_path/'install';root.mkdir()
    marker=root/'pkg/share/ament_index/resource_index/packages/pkg'
    marker.parent.mkdir(parents=True);marker.touch()
    script=root/'pkg/lib/pkg/runner';script.parent.mkdir(parents=True)
    script.write_text('#!/usr/bin/python3\n');script.chmod(0o500)
    return root,script


def test_actual_installed_tree_is_distinct_from_source_or_process_proof(tmp_path):
    root,script=install(tmp_path)
    value=attest_install(root,source_release_id='release',expected_packages=['pkg'])
    assert verify_install(value)['verified']
    row=attest_executable(value,'component','pkg/lib/pkg/runner')
    assert row['executable']==str(script) and not row['process_loaded_verified']
    assert not value['source_to_build_binding_verified'] and not value['motion_authorized']
    save_manifest(tmp_path/'manifest.json',value)
    with pytest.raises(FileExistsError):save_manifest(tmp_path/'manifest.json',value)


@pytest.mark.parametrize('change',['extra','delete','content','mode'])
def test_extra_missing_changed_or_nonexecutable_file_invalidates_install(tmp_path,change):
    root,script=install(tmp_path)
    value=attest_install(root,source_release_id='release',expected_packages=['pkg'])
    if change=='extra':(root/'unexpected.py').write_text('additional importable code')
    elif change=='delete':script.unlink()
    elif change=='content':
        script.chmod(0o700);script.write_text('changed');script.chmod(0o500)
    else:script.chmod(0o400)
    assert not verify_install(value)['verified']
    with pytest.raises(ValueError):attest_executable(value,'component','pkg/lib/pkg/runner')


def test_missing_packages_symlinks_secrets_and_relocation_are_rejected(tmp_path):
    root,script=install(tmp_path)
    with pytest.raises(ValueError):attest_install(root,source_release_id='release',expected_packages=['missing'])
    (root/'link').symlink_to(script)
    with pytest.raises(ValueError):attest_install(root,source_release_id='release',expected_packages=['pkg'])
    (root/'link').unlink();(root/'access_token').write_text('never packaged')
    with pytest.raises(ValueError):attest_install(root,source_release_id='release',expected_packages=['pkg'])


@pytest.mark.parametrize('path',['../runner','/bin/true','pkg//lib/pkg/runner','pkg/no-such-file'])
def test_launcher_attestation_cannot_select_unlisted_program(tmp_path,path):
    root,_=install(tmp_path)
    value=attest_install(root,source_release_id='release',expected_packages=['pkg'])
    with pytest.raises(ValueError):attest_executable(value,'component',path)
