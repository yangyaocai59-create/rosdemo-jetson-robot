"""Frozen source/build binding with an explicit inert compiler fixture."""
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace as S
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.frozen_build import build_plan,build_frozen_release,inspect_built_release,_run_compiler
from framework.release_manifest import package_source


def release(tmp_path):
    source=tmp_path/'mutable';package=source/'src/pkg';package.mkdir(parents=True)
    (package/'package.xml').write_text('<package><name>pkg</name></package>')
    (package/'runner.py').write_text('print("inert fixture only")\n')
    root=tmp_path/'frozen'
    package_source(source,root,['src/pkg/package.xml','src/pkg/runner.py'])
    return root


def compiler(command,*,cwd,stdout,stderr,timeout,env):
    assert cwd.name=='source' and env.get('PYTHONDONTWRITEBYTECODE')=='1'
    assert not set(env)&{'PYTHONPATH','AMENT_PREFIX_PATH','LD_LIBRARY_PATH','BASH_ENV','ROS_DOMAIN_ID'}
    assert '--symlink-install' not in command
    install=Path(command[command.index('--install-base')+1])
    marker=install/'pkg/share/ament_index/resource_index/packages/pkg'
    marker.parent.mkdir(parents=True);marker.touch()
    binary=install/'pkg/lib/pkg/runner';binary.parent.mkdir(parents=True)
    binary.write_text('inert compiler output');binary.chmod(0o500)
    return S(returncode=0,compiler_cleanup_verified=True)


def test_whole_frozen_snapshot_is_the_only_build_input_and_load_proof_is_separate(tmp_path,monkeypatch):
    root=release(tmp_path)
    monkeypatch.setenv('PYTHONPATH','/unrelated/old/install')
    monkeypatch.setenv('BASH_ENV','/unrelated/startup.sh')
    plan=build_plan(root)
    assert plan['packages']==['pkg'] and not (root/'build_receipt.json').exists()
    result=build_frozen_release(root,runner=compiler)
    assert result['source_to_build_binding_verified'] and result['complete']
    assert not result['loaded_processes_verified'] and not result['motion_authorized']
    assert inspect_built_release(root)['verified']
    with pytest.raises(ValueError,match='new build'):build_frozen_release(root,runner=compiler)


@pytest.mark.parametrize('change',('content','extra','writable','symlink'))
def test_changed_source_is_rejected_before_a_compiler_can_run(tmp_path,change):
    root=release(tmp_path);p=root/'source/src/pkg/runner.py'
    if change in ('extra','symlink'):p.parent.chmod(0o700)
    if change=='content':p.chmod(0o600);p.write_text('changed');p.chmod(0o400)
    elif change=='extra':(p.parent/'unexpected.py').write_text('extra')
    elif change=='writable':p.chmod(0o600)
    else:p.unlink();p.symlink_to('/etc/hostname')
    if change in ('extra','symlink'):p.parent.chmod(0o500)
    with pytest.raises(ValueError):build_frozen_release(root,runner=lambda *a,**k:pytest.fail('compiler ran'))
    assert not (root/'build_receipt.json').exists()


@pytest.mark.parametrize('failure',('exit','timeout','source_change'))
def test_partial_build_evidence_is_kept_without_activation_or_automatic_retry(tmp_path,failure):
    root=release(tmp_path)
    def failed(*args,**kwargs):
        if failure=='exit':return S(returncode=7)
        if failure=='timeout':raise subprocess.TimeoutExpired(args[0],1)
        result=compiler(*args,**kwargs)
        p=root/'source/src/pkg/runner.py';p.chmod(0o600);p.write_text('changed after compilation')
        return result
    report=build_frozen_release(root,runner=failed)
    assert report['complete'] and not report['source_to_build_binding_verified']
    assert (root/'build_receipt.json').exists() and (root/'build.log').exists()
    with pytest.raises(ValueError):inspect_built_release(root)


def test_mixed_or_changed_install_and_forged_plan_are_rejected(tmp_path):
    root=release(tmp_path);build_frozen_release(root,runner=compiler)
    target=root/'install/pkg/lib/pkg/runner';target.chmod(0o700);target.write_text('mixed old output')
    assert not inspect_built_release(root)['verified']
    report=json.loads((root/'build_receipt.json').read_text())
    report['plan']['source_directory']='/mutable/source'
    (root/'build_receipt.json').write_text(json.dumps(report))
    with pytest.raises(ValueError,match='receipt'):inspect_built_release(root)


def test_colcon_discovery_does_not_require_nested_library_or_ignored_package_install_markers(tmp_path):
    source=tmp_path/'mutable';root=tmp_path/'frozen'
    paths={'src/pkg/package.xml':'<package><name>pkg</name></package>',
           'src/pkg/lib/sdk/package.xml':'<package><name>embedded_sdk</name></package>',
           'src/ignored/package.xml':'<package><name>ignored_pkg</name></package>',
           'src/ignored/COLCON_IGNORE':''}
    for name,value in paths.items():
        p=source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(value)
    package_source(source,root,paths)
    assert build_plan(root)['packages']==['pkg']


def test_real_inert_compiler_timeout_reaps_its_exact_group(tmp_path):
    with (tmp_path/'compiler.log').open('wb') as stream:
        with pytest.raises(subprocess.TimeoutExpired) as raised:
            _run_compiler([sys.executable,'-I','-c','import time; time.sleep(10)'],
                cwd=tmp_path,stdout=stream,stderr=subprocess.STDOUT,timeout=.1,env={'PATH':'/usr/bin:/bin'})
    assert raised.value.compiler_cleanup_verified is True


def test_injected_success_without_cleanup_evidence_is_not_a_verified_build(tmp_path):
    root=release(tmp_path)
    def unverified(*args,**kwargs):
        result=compiler(*args,**kwargs)
        return S(returncode=result.returncode)
    result=build_frozen_release(root,runner=unverified)
    assert result['reason_code']=='FROZEN_COMPILER_CLEANUP_UNVERIFIED'
    assert not result['source_to_build_binding_verified']
    with pytest.raises(ValueError):inspect_built_release(root)


def test_a_symlinked_source_root_is_not_a_frozen_snapshot(tmp_path):
    root=release(tmp_path)
    # Deliberately change the sealed root's parent link for this tamper test.
    # Linux requires write access to the moved directory when '..' changes.
    (root/'source').chmod(0o700)
    (root/'source').rename(tmp_path/'outside')
    (tmp_path/'outside').chmod(0o500)
    (root/'source').symlink_to(tmp_path/'outside',target_is_directory=True)
    with pytest.raises(ValueError,match='regular frozen source'):build_plan(root)


def test_writable_source_directory_is_rejected_even_with_unchanged_files(tmp_path):
    root=release(tmp_path);(root/'source/src/pkg').chmod(0o700)
    with pytest.raises(ValueError,match='read-only frozen source directories'):build_plan(root)
