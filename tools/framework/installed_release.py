"""Inventory of an entire colcon install, separate from source/load attestations.

No build, activation, process startup, pointer change or state migration here.
Absolute installation prefix is retained: CMake/colcon artifacts are not assumed
relocatable. The artifact list includes bytecode and executable permissions.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from framework.authority_protocol import identifier
from framework.release_manifest import manifest_copy,tree_digest


def _root(path):
    path=Path(path).absolute()
    if path.is_symlink() or not path.is_dir():raise ValueError('regular installation directory required')
    return path.resolve()


def _inventory(root):
    files={}
    for folder,dirs,names in os.walk(root,followlinks=False):
        for name in dirs:
            if (Path(folder)/name).is_symlink():raise ValueError('installation directory symlink forbidden')
        for name in names:
            path=Path(folder)/name
            before=path.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_size>512*1024*1024:
                raise ValueError('regular bounded installed artifact required')
            relative=str(path.relative_to(root))
            if name=='access_token' or name=='.env' or name.startswith('.env.'):
                raise ValueError('runtime secret in installation')
            hashed=hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):hashed.update(block)
            after=path.lstat()
            attrs=lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
            if attrs(before)!=attrs(after):raise ValueError('installation changed during inventory')
            files[relative]=dict(sha256=hashed.hexdigest(),bytes=before.st_size,
                                 mode=stat.S_IMODE(before.st_mode))
            if len(files)>20000:raise ValueError('installation inventory capacity reached')
    if not files:raise ValueError('empty installation')
    return dict(sorted(files.items()))


def attest_install(install,*,source_release_id,expected_packages):
    root=_root(install);identifier(source_release_id,'source release')
    if not isinstance(expected_packages,(tuple,list)) or not expected_packages:
        raise ValueError('explicit expected package list required')
    packages=sorted(set(identifier(p,'package') for p in expected_packages))
    files=_inventory(root)
    for package in packages:
        marker=f'{package}/share/ament_index/resource_index/packages/{package}'
        if marker not in files:raise ValueError('missing installed package: '+package)
    return dict(schema_version=1,artifact_kind='colcon_installed_tree',install_prefix=str(root),
                relocatable=False,installed_files=files,installed_tree_digest=tree_digest(files),
                observed_source_release_id=source_release_id,expected_packages=packages,
                source_to_build_binding_verified=False,loaded_processes_verified=False,
                hardware_verified=False,motion_authorized=False,created_unix_s=time.time())


def verify_install(manifest):
    value=manifest_copy(manifest)
    if (type(value.get('schema_version')) is not int or value['schema_version']!=1
            or value.get('artifact_kind')!='colcon_installed_tree' or value.get('relocatable') is not False):
        raise ValueError('unsupported installed manifest')
    expected=value['installed_files']
    if not isinstance(expected,dict) or tree_digest(expected)!=value['installed_tree_digest']:
        raise ValueError('installed manifest digest invalid')
    actual=_inventory(_root(value['install_prefix']))
    changed=sorted(k for k in actual.keys()&expected.keys() if actual[k]!=expected[k])
    added=sorted(actual.keys()-expected.keys());removed=sorted(expected.keys()-actual.keys())
    return dict(verified=not(changed or added or removed),changed=changed,added=added,removed=removed,
                scope='entire_observed_install_tree',source_to_build_binding_verified=False,
                loaded_processes_verified=False,motion_authorized=False)


def attest_executable(manifest,component,relative_executable):
    """Launcher evidence only; never claims a running process loaded this code."""
    identifier(component)
    check=verify_install(manifest)
    if not check['verified']:raise ValueError('installed release changed')
    relative=Path(relative_executable)
    if (not isinstance(relative_executable,str) or relative.is_absolute() or '..' in relative.parts
            or str(relative)!=relative_executable):raise ValueError('installed relative executable required')
    row=manifest['installed_files'].get(relative_executable)
    if row is None or not row['mode']&0o111:raise ValueError('unlisted or nonexecutable component')
    return dict(component=component,executable=str(Path(manifest['install_prefix'])/relative),
                sha256=row['sha256'],installed_tree_digest=manifest['installed_tree_digest'],
                attestation='launcher_attested',process_loaded_verified=False,motion_authorized=False)


def save_manifest(path,value):
    path=Path(path)
    with path.open('x') as stream:
        json.dump(manifest_copy(value),stream,sort_keys=True,indent=2,allow_nan=False)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())
