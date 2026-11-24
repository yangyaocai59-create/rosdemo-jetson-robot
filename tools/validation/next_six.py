#!/usr/bin/env python3
"""Unified six-work-package software validation. No robot stack or motion.

Optional ROS build uses seven packages and twelve isolated localhost previews.
Reports preserve first failures; output must always be a new directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from validation.release_inventory import collect
from framework.frozen_build import _run_compiler


def clean_ros_environment():
    """No inherited workspace overlay, shell hooks, Python path or credentials."""
    env={key:os.environ[key] for key in ('HOME','USER','LOGNAME','LANG') if key in os.environ}
    env.update(PATH='/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
        PYTHONDONTWRITEBYTECODE='1',CMAKE_BUILD_PARALLEL_LEVEL='2',MAKEFLAGS='-j2')
    return env


def ros_build_command(output):
    output=Path(output).resolve()
    args=['--log-base',str(output/'ros_colcon_logs'),'build','--base-paths',
        'src/rosdemo_motion_guard','src/rosdemo_localization_context','src/rosdemo_navigation',
        'src/rosdemo_task_interfaces','src/rosdemo_mapping','src/rosdemo_exploration',
        'src/rosdemo_auto_mapping','--build-base',str(output/'ros_build'),
        '--install-base',str(output/'ros_install'),'--parallel-workers','2',
        '--event-handlers','console_direct+','--cmake-args','-DBUILD_TESTING=OFF']
    return ['/bin/bash','--noprofile','--norc','-c',
        'set -eo pipefail\nsource /opt/ros/humble/setup.bash\nexec /usr/bin/colcon "$@"',
        'foundation-candidate-build',*args]


def source_code_inventory():
    listing=collect(ROOT)
    if listing['file_read_errors']:raise RuntimeError('source inventory incomplete')
    return {name:info['sha256'] for name,info in listing['files'].items() if not name.startswith('docs/')}


def run(output,build_ros=False):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    before=source_code_inventory()
    rows=[]
    report=dict(schema_version=1,started_unix_s=time.time(),scope='software_only',source_before=before,
                checks=rows,complete=False,motion_submitted=False,hardware_verified=False,
                production_chain_replaced=False,action_motion_enabled=False)
    def save():
        (output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    def command(name,args,timeout=180,env=None,owned_build=False):
        path=output/(name+'.log')
        cleanup=None
        try:
            with path.open('wb') as stream:
                result=(_run_compiler if owned_build else subprocess.run)(
                                      args,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout,
                                      env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1') if env is None else env)
            cleanup=getattr(result,'compiler_cleanup_verified',None)
            passed=result.returncode==0 and (not owned_build or cleanup is True)
        except (OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
            passed=False
            cleanup=getattr(exc,'compiler_cleanup_verified',None)
            with path.open('a') as stream:stream.write('\n'+type(exc).__name__+'\n')
        row=dict(name=name,passed=passed,log=str(path))
        if owned_build:row.update(compiler_cleanup_verified=cleanup,scope='owned_candidate_build_group')
        rows.append(row);save()
        return passed
    def junit_ok(path):
        try:
            counts={key:0 for key in ('tests','errors','failures','skipped')}
            for suite in ET.parse(path).iter('testsuite'):
                for key in counts:counts[key]+=int(suite.get(key,0))
            return counts,counts['tests']>0 and not any(counts[key] for key in ('errors','failures','skipped'))
        except (OSError,ValueError,ET.ParseError):return {},False
    save()
    command('foundation',[sys.executable,'tools/validation/foundation.py','--run','--output',str(output/'foundation')])
    broad=output/'camera_skills_voice_planning.xml'
    command('component_tests',[sys.executable,'-m','pytest','-q','-ra','--import-mode=importlib',
        'tools/camera/tests','tools/skills/tests','tools/voice/tests','tools/planning/tests','tools/validation/tests',
        '--ignore=tools/voice/tests/test_endpoint.py','--junitxml='+str(broad)])
    counts,passed=junit_ok(broad);rows[-1].update(counts);rows[-1]['passed'] &= passed
    # Explicit reviewed files only. integration_*.py are explicit hardware/
    # launch tools and must never become part of this software-only command.
    # ROS types/launch classes are imported, but all executable launch ports in
    # this reviewed unit directory are fakes; no rclpy.init/device startup.
    room_xml=output/'room_mapping_units.xml'
    room_env={key:os.environ[key] for key in ('HOME','USER','LOGNAME','LANG') if key in os.environ}
    room_env.update(PATH='/usr/bin:/bin:/usr/local/bin',PYTHONDONTWRITEBYTECODE='1',
                    ROS_DOMAIN_ID='144',ROS_LOCALHOST_ONLY='1',RMW_IMPLEMENTATION='rmw_fastrtps_cpp')
    room_tests=['src/rosdemo_auto_mapping/test/'+name for name in (
        'test_core.py','test_cli.py','test_session_plan.py','test_action_race.py','test_stop_evidence.py',
        'test_saved_localization.py','test_saved_evidence.py','test_navigation_identity.py','test_managed_executor.py')]
    # Constructs launch descriptions only; Node.execute is explicitly forbidden.
    room_tests.append('src/rosdemo_navigation/test/test_source_launch.py')
    command('room_mapping_units',['/bin/bash','--noprofile','--norc','-c',
        'set -eo pipefail\nsource /opt/ros/humble/setup.bash\nexec /usr/bin/python3 -B -m pytest "$@"',
        'room-mapping-unit-tests','-q','-ra','--import-mode=importlib','-o','python_files=test_*.py',*room_tests,
        '--junitxml='+str(room_xml)],env=room_env)
    counts,passed=junit_ok(room_xml);rows[-1].update(counts);rows[-1]['passed'] &= passed
    rows[-1]['scope']='pure_room_mapping_units_with_ros_types_no_nodes'
    voice_python=ROOT/'.venv-voice/bin/python'
    command('voice_endpoint',[str(voice_python),'tools/validation/voice_endpoint_offline.py','--output',str(output/'voice_endpoint.json')])
    command('fault_matrix',[sys.executable,'tools/validation/faults/scenario_runner.py','--run','--output',str(output/'fault_matrix')])
    if build_ros:
        install=output/'ros_install'
        built=command('ros_build',ros_build_command(output),timeout=240,
            env=clean_ros_environment(),owned_build=True)
        if built:
            mismatches=[]
            for name in ('authority_protocol.py','authority_ipc.py','motion_authority.py','handoff.py',
                         'navigation_source.py','navigation_ingress.py'):
                actual=install/'rosdemo_motion_guard/share/rosdemo_motion_guard/core/framework'/name
                expected=ROOT/'tools/framework'/name
                if not actual.is_file() or actual.read_bytes()!=expected.read_bytes():mismatches.append(name)
            for name in ('framework/errors.py','framework/authority_protocol.py','framework/navigation_observation.py','framework/mapping_execution.py','framework/execution_health.py','framework/mapping_result.py',
                         'skills/navigation_goal.py','skills/navigation_transport.py'):
                actual=install/'rosdemo_auto_mapping/share/rosdemo_auto_mapping/core'/name
                expected=ROOT/'tools'/name
                if not actual.is_file() or actual.read_bytes()!=expected.read_bytes():mismatches.append('mapping/'+name)
            for name in ('navigation_owner_api.json','launch/navigation.launch.py'):
                actual=install/'rosdemo_navigation/share/rosdemo_navigation'/name
                expected=ROOT/'src/rosdemo_navigation'/name
                if not actual.is_file() or actual.read_bytes()!=expected.read_bytes():mismatches.append('navigation/'+name)
            rows.append(dict(name='installed_core_matches',passed=not mismatches,mismatches=mismatches))
            if not mismatches:
                command('ros_preview',['bash','tools/validation/run_foundation_ros_preview.sh',str(install),str(output/'ros_preview'),str(ROOT)],timeout=30)
                command('localization_ros_preview',['bash','tools/validation/run_localization_gateway_ros_preview.sh',
                    str(install),str(output/'localization_ros_preview'),str(ROOT)],timeout=30)
                command('navigation_source_ros_preview',['bash','tools/validation/run_navigation_source_ros_preview.sh',
                    str(install),str(output/'navigation_source_ros_preview'),str(ROOT)],timeout=30)
                command('control_observer_ros_preview',['bash','tools/validation/run_control_observer_ros_preview.sh',
                    str(install),str(output/'control_observer_ros_preview'),str(ROOT)],timeout=30)
                command('source_lifecycle_ros_preview',['bash','tools/validation/run_source_lifecycle_ros_preview.sh',
                    str(install),str(output/'source_lifecycle_ros_preview'),str(ROOT)],timeout=30)
                command('control_route_launch_preview',['bash','tools/validation/run_control_route_launch_preview.sh',
                    str(install),str(output/'control_route_launch_preview'),str(ROOT)],timeout=30)
                command('managed_control_ros_preview',['bash','tools/validation/run_managed_control_ros_preview.sh',
                    str(install),str(output/'managed_control_ros_preview'),str(ROOT)],timeout=40)
                command('mapping_navigation_ros_preview',['bash','tools/validation/run_mapping_navigation_ros_preview.sh',
                    str(install),str(output/'mapping_navigation_ros_preview'),str(ROOT)],timeout=30)
                command('mapping_initialization_ros_preview',['bash','tools/validation/run_mapping_initialization_ros_preview.sh',
                    str(install),str(output/'mapping_initialization_ros_preview'),str(ROOT)],timeout=30)
                command('managed_mapping_ros_preview',['bash','tools/validation/run_managed_mapping_ros_preview.sh',
                    str(install),str(output/'managed_mapping_ros_preview'),str(ROOT)],timeout=30)
                command('navigation_observer_ros_preview',['bash','tools/validation/run_navigation_observer_ros_preview.sh',
                    str(install),str(output/'navigation_observer_ros_preview'),str(ROOT)],timeout=30)
                command('navigation_installed_ros_preview',['bash','tools/validation/run_navigation_installed_ros_preview.sh',
                    str(install),str(output/'navigation_installed_ros_preview'),str(ROOT)],timeout=65)
    after=source_code_inventory()
    report.update(source_after=after,source_unchanged=before==after,complete=True,
                  all_passed=before==after and bool(rows) and all(row['passed'] for row in rows))
    save();print(output/'report.json')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',action='store_true');p.add_argument('--build-ros',action='store_true')
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    if not args.run:
        print('未执行。软件验证：--run --output NEW_DIRECTORY；可选 --build-ros（仅隔离测试话题）。');return 0
    if args.output is None:p.error('--output required')
    result=run(args.output,args.build_ros)
    return 0 if result['all_passed'] else 1


if __name__=='__main__':raise SystemExit(main())
