"""Build ONLY a separately frozen source snapshot into a new colcon prefix.

No ROS launch, robot IO, deployment pointer, Git or activation. Source/build
binding is distinct from reproducibility, dependency attestation and loaded
process identity. Partial evidence is retained and never reused for a retry.
"""
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from framework.authority_protocol import number
from framework.installed_release import attest_install,save_manifest,verify_install
from framework.persistence import write_json
from framework.release_manifest import manifest_copy,tree_digest,verify_tree
from framework.frozen_dependencies import verify_dependencies


def _group_gone(pid):
    try:os.killpg(pid,0)
    except ProcessLookupError:return True
    return False


def _run_compiler(command,*,cwd,stdout,stderr,timeout,env):
    """Own one bounded build group; never leave its cleanup to shell timeout.

    A reaped/exited leader does not authorize signalling a possibly reused
    numeric group. In that case preserve UNKNOWN/failure, not build success.
    """
    process=subprocess.Popen(command,cwd=cwd,stdout=stdout,stderr=stderr,env=env,
        stdin=subprocess.DEVNULL,start_new_session=True,close_fds=True)
    try:
        code=process.wait(timeout=timeout)
    except BaseException as exc:
        try:
            if process.poll() is None:
                os.killpg(process.pid,signal.SIGTERM)
                try:process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    if process.poll() is None:os.killpg(process.pid,signal.SIGKILL)
            process.wait(timeout=1.)
            clean=_group_gone(process.pid)
        except (OSError,subprocess.TimeoutExpired):clean=False
        exc.compiler_cleanup_verified=clean
        raise
    if not _group_gone(process.pid):
        error=RuntimeError('FROZEN_COMPILER_GROUP_UNRESOLVED')
        error.compiler_cleanup_verified=False
        raise error
    result=subprocess.CompletedProcess(command,code)
    result.compiler_cleanup_verified=True
    return result


def _ros_packages(folder):
    # colcon stops recursive discovery at a package root. In particular,
    # slam_toolbox/lib/karto_sdk/package.xml is an embedded build dependency,
    # not a separately discovered/installable colcon package. Preserve ignore
    # markers and never count every nested package.xml as an independent node.
    packages=[]
    for directory,dirs,files in os.walk(folder,followlinks=False):
        dirs[:]=sorted(d for d in dirs if not d.startswith('.'))
        if any(marker in files for marker in ('COLCON_IGNORE','AMENT_IGNORE','CATKIN_IGNORE')):
            dirs[:]=[];continue
        if 'package.xml' not in files:continue
        element=ET.parse(Path(directory)/'package.xml').getroot().find('name')
        name=None if element is None else element.text
        if not isinstance(name,str) or re.fullmatch('[a-z][a-z0-9_]{0,63}',name) is None:
            raise ValueError('invalid package in frozen source')
        packages.append(name);dirs[:]=[]
    return packages


def inspect_source(directory):
    directory=Path(directory).absolute()
    if directory.is_symlink():raise ValueError('regular frozen release required')
    directory=directory.resolve()
    manifest=manifest_copy(json.loads((directory/'manifest.json').read_text()))
    if (type(manifest.get('schema_version')) is not int or manifest['schema_version']!=1
            or manifest.get('release_id')!=tree_digest(manifest.get('source_files',{}))):
        raise ValueError('invalid frozen source manifest')
    source=directory/'source';files=manifest['source_files']
    if source.is_symlink() or not source.is_dir():raise ValueError('regular frozen source directory required')
    checked=verify_tree(source,files)
    actual={str(p.relative_to(source)) for p in source.rglob('*') if not p.is_dir() or p.is_symlink()}
    if not checked['verified'] or actual!=set(files):raise ValueError('frozen source changed or contains extra files')
    if any((source/name).stat().st_mode&0o222 for name in files):
        raise ValueError('read-only frozen source files required')
    if any(p.stat().st_mode&0o222 for p in [source,*[p for p in source.rglob('*') if p.is_dir()]]):
        raise ValueError('read-only frozen source directories required')
    packages=_ros_packages(source/'src')
    if not packages or len(packages)!=len(set(packages)):raise ValueError('distinct frozen packages required')
    return directory,manifest,sorted(packages)


def build_plan(directory):
    root,manifest,packages=inspect_source(directory)
    dependencies=verify_dependencies(root)
    paths=[str(root/'source/src'),*dependencies['paths']]
    for folder in dependencies['paths']:
        for name in _ros_packages(folder):
            if name in packages:raise ValueError('duplicate pinned dependency package')
            packages.append(name)
    packages.sort()
    underlay=Path('/opt/ros/humble/setup.bash')
    if not underlay.is_file() or not Path('/usr/bin/colcon').is_file():
        raise ValueError('local Humble/colcon underlay unavailable')
    args=['--log-base',str(root/'colcon_logs'),'build','--base-paths',*paths,
        '--packages-select',*packages,'--build-base',str(root/'build'),'--install-base',str(root/'install'),
        '--parallel-workers','2','--event-handlers','console_direct+','--cmake-args','-DBUILD_TESTING=OFF']
    command=['/bin/bash','--noprofile','--norc','-c',
        'set -eo pipefail; source /opt/ros/humble/setup.bash; exec /usr/bin/colcon "$@"',
        'foundation-frozen-build',*args]
    return dict(schema_version=1,release_id=manifest['release_id'],source_files=manifest['source_files'],
        source_directory=str(root/'source'),install_prefix=str(root/'install'),packages=packages,command=command,
        dependencies=dependencies,
        underlay='/opt/ros/humble',scope='entire_frozen_workspace_source',motion_submitted=False)


def build_frozen_release(directory,*,timeout_s=600.,runner=None):
    number(timeout_s,'frozen build timeout',minimum=1,maximum=1800)
    plan=build_plan(directory);root=Path(directory).resolve()
    for name in ('build','install','colcon_logs','build_receipt.json','installed_manifest.json','build.log'):
        if (root/name).exists():raise ValueError('new build destination required; preserve previous evidence')
    report=dict(schema_version=1,plan=plan,started_unix_s=time.time(),complete=False,build_exit_code=None,
        source_before_verified=True,source_after_verified=False,source_to_build_binding_verified=False,
        reproducible_build_verified=False,loaded_processes_verified=False,motion_authorized=False,
        compiler_cleanup_verified=None,compiler_runner_scope='owned_colcon_process_group' if runner is None else 'injected_compiler',
        toolchain=dict(python=platform.python_version(),executable=sys.executable,platform=platform.platform()),
        reason_code=None)
    write_json(root/'build_receipt.json',report)
    # Carry no old ROS overlays, Python import path, shell startup hooks or
    # access tokens. Preserve HOME as the user's real HOME, not a task variable.
    env={key:os.environ[key] for key in ('HOME','USER','LOGNAME','LANG') if key in os.environ}
    env.update(PATH='/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
        PYTHONDONTWRITEBYTECODE='1',CMAKE_BUILD_PARALLEL_LEVEL='2',MAKEFLAGS='-j2')
    try:
        with (root/'build.log').open('xb') as log:
            result=(runner or _run_compiler)(plan['command'],cwd=root/'source',stdout=log,stderr=subprocess.STDOUT,
                          timeout=timeout_s,env=env)
        report['build_exit_code']=result.returncode
        report['compiler_cleanup_verified']=getattr(result,'compiler_cleanup_verified',None)
        if report['compiler_cleanup_verified'] is not True:raise RuntimeError('FROZEN_COMPILER_CLEANUP_UNVERIFIED')
        if result.returncode!=0:raise RuntimeError('FROZEN_BUILD_FAILED')
        after_plan=build_plan(root)
        packages=after_plan['packages']
        if after_plan!=plan:
            raise ValueError('FROZEN_SOURCE_CHANGED_DURING_BUILD')
        report['source_after_verified']=True
        install=attest_install(root/'install',source_release_id=plan['release_id'],expected_packages=packages)
        # Seal the newly built prefix, never the existing deployment. File
        # hashes AND final modes are inventoried after this explicit step.
        for relative,row in install['installed_files'].items():
            (root/'install'/relative).chmod(row['mode']&~0o222)
        for directory in sorted((p for p in (root/'install').rglob('*') if p.is_dir()),
                                key=lambda p:len(p.parts),reverse=True):
            directory.chmod(directory.stat().st_mode&0o777&~0o222)
        (root/'install').chmod((root/'install').stat().st_mode&0o777&~0o222)
        install=attest_install(root/'install',source_release_id=plan['release_id'],expected_packages=packages)
        save_manifest(root/'installed_manifest.json',install)
        report.update(source_to_build_binding_verified=True,installed_tree_digest=install['installed_tree_digest'])
    except Exception as exc:
        if getattr(exc,'compiler_cleanup_verified',None) is not None:
            report['compiler_cleanup_verified']=exc.compiler_cleanup_verified
        report['reason_code']='FROZEN_BUILD_TIMEOUT' if isinstance(exc,subprocess.TimeoutExpired) else str(exc)[:200]
    finally:
        if not report['source_to_build_binding_verified'] and report['reason_code'] is None:
            report['reason_code']='FROZEN_BUILD_INTERRUPTED'
        report.update(complete=True,finished_unix_s=time.time())
        write_json(root/'build_receipt.json',report)
    return report


def inspect_built_release(directory):
    root,manifest,_=inspect_source(directory)
    receipt=manifest_copy(json.loads((root/'build_receipt.json').read_text()))
    plan=build_plan(root)
    if (type(receipt.get('schema_version')) is not int or receipt['schema_version']!=1
            or receipt.get('complete') is not True or type(receipt.get('build_exit_code')) is not int
            or receipt['build_exit_code']!=0 or receipt.get('reason_code') is not None
            or receipt.get('compiler_cleanup_verified') is not True
            or receipt.get('source_before_verified') is not True or receipt.get('source_after_verified') is not True
            or receipt.get('source_to_build_binding_verified') is not True or receipt.get('plan')!=plan):
        raise ValueError('frozen build receipt incomplete or changed')
    installed=manifest_copy(json.loads((root/'installed_manifest.json').read_text()))
    if (installed.get('observed_source_release_id')!=manifest['release_id']
            or installed.get('install_prefix')!=plan['install_prefix']
            or installed.get('expected_packages')!=plan['packages']
            or installed.get('installed_tree_digest')!=receipt.get('installed_tree_digest')):
        raise ValueError('build and installed artifact identity mismatch')
    checked=verify_install(installed)
    return dict(verified=checked['verified'],release_id=manifest['release_id'],
        source_to_build_binding_verified=checked['verified'],installed_tree_digest=installed['installed_tree_digest'],
        loaded_processes_verified=False,reproducible_build_verified=False,motion_authorized=False,
        changed=checked['changed'],added=checked['added'],removed=checked['removed'])
