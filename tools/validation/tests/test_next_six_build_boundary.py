"""Candidate pipeline with inert ports: overlays, incomplete cleanup, previews."""
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from validation import next_six


def fake_pipeline(monkeypatch, *, cleanup=True, missing_mapping_core=False, missing_navigation_marker=False):
    calls=[]
    monkeypatch.setattr(next_six,'source_code_inventory',lambda:{'source.py':'same'})
    def command(args,**kwargs):
        calls.append((args,kwargs))
        for arg in args:
            if arg.startswith('--junitxml='):
                Path(arg.split('=',1)[1]).write_text('<testsuites><testsuite tests="1" errors="0" failures="0" skipped="0"/></testsuites>')
        return subprocess.CompletedProcess(args,0)
    def compiler(args,**kwargs):
        calls.append((args,kwargs))
        install=Path(args[args.index('--install-base')+1])
        groups={
            'rosdemo_motion_guard':('framework/authority_protocol.py','framework/authority_ipc.py',
                'framework/motion_authority.py','framework/handoff.py','framework/navigation_source.py','framework/navigation_ingress.py'),
            'rosdemo_auto_mapping':('framework/errors.py','framework/authority_protocol.py',
                'framework/navigation_observation.py','framework/mapping_execution.py','framework/execution_health.py','framework/mapping_result.py',
                'skills/navigation_goal.py','skills/navigation_transport.py')}
        for package,names in groups.items():
            for name in names:
                if missing_mapping_core and name=='skills/navigation_transport.py':continue
                target=install/package/'share'/package/'core'/name
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes((next_six.ROOT/'tools'/name).read_bytes())
        for name in ('navigation_owner_api.json','launch/navigation.launch.py'):
            if missing_navigation_marker and name=='navigation_owner_api.json':continue
            target=install/'rosdemo_navigation/share/rosdemo_navigation'/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes((next_six.ROOT/'src/rosdemo_navigation'/name).read_bytes())
        result=subprocess.CompletedProcess(args,0);result.compiler_cleanup_verified=cleanup
        return result
    monkeypatch.setattr(next_six.subprocess,'run',command)
    monkeypatch.setattr(next_six,'_run_compiler',compiler)
    return calls


def test_candidate_build_drops_old_overlay_and_runs_both_new_boundaries(tmp_path,monkeypatch):
    for name in ('PYTHONPATH','AMENT_PREFIX_PATH','CMAKE_PREFIX_PATH','BASH_ENV','GITHUB_TOKEN'):
        monkeypatch.setenv(name,'must-not-enter-build')
    calls=fake_pipeline(monkeypatch)
    report=next_six.run(tmp_path/'new',build_ros=True)
    assert report['all_passed'] is True
    build=[(args,kw) for args,kw in calls if '--base-paths' in args]
    assert len(build)==1
    args,kwargs=build[0]
    assert args[:3]==['/bin/bash','--noprofile','--norc']
    assert '/opt/ros/humble/setup.bash' in args[4]
    assert set(kwargs['env']).isdisjoint(('PYTHONPATH','AMENT_PREFIX_PATH','CMAKE_PREFIX_PATH','BASH_ENV','GITHUB_TOKEN'))
    assert args[args.index('--base-paths')+1:args.index('--build-base')][-1]=='src/rosdemo_auto_mapping'
    previews=[args for args,_ in calls if args[0]=='bash']
    assert len(previews)==12
    assert any('run_mapping_navigation_ros_preview.sh' in args[1] for args in previews)
    assert any('run_mapping_initialization_ros_preview.sh' in args[1] for args in previews)
    assert any('run_managed_mapping_ros_preview.sh' in args[1] for args in previews)
    assert any('run_navigation_observer_ros_preview.sh' in args[1] for args in previews)
    assert any('run_navigation_installed_ros_preview.sh' in args[1] for args in previews)
    managed=[args for args in previews if 'run_managed_control_ros_preview.sh' in args[1]]
    assert len(managed)==1 and managed[0][4]==str(next_six.ROOT)


@pytest.mark.parametrize('cleanup,missing_core',[(False,False),(True,True)])
def test_zero_build_exit_without_cleanup_or_mapping_core_never_runs_previews(tmp_path,monkeypatch,cleanup,missing_core):
    calls=fake_pipeline(monkeypatch,cleanup=cleanup,missing_mapping_core=missing_core)
    report=next_six.run(tmp_path/'new',build_ros=True)
    assert report['all_passed'] is False
    assert not any(args[0]=='bash' for args,_ in calls)
    if not cleanup:
        assert next(row for row in report['checks'] if row['name']=='ros_build')['compiler_cleanup_verified'] is False


def test_missing_navigation_install_marker_never_runs_previews(tmp_path,monkeypatch):
    calls=fake_pipeline(monkeypatch,missing_navigation_marker=True)
    report=next_six.run(tmp_path/'new',build_ros=True)
    assert not report['all_passed'] and not any(args[0]=='bash' for args,_ in calls)
    row=next(row for row in report['checks'] if row['name']=='installed_core_matches')
    assert row['mismatches']==['navigation/navigation_owner_api.json']
