"""Read-only release verification and explicit source snapshot packaging.

No service activation, firmware query, state migration or Git mutation.
Installed and self-reported identities are deliberately separate facts.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
from framework.authority_protocol import AuthorityError, identifier, json_copy

MAX_FILE_BYTES = 8*1024*1024
MAX_MANIFEST_BYTES = 8*1024*1024


def manifest_copy(value):
    # A source manifest is intentionally much larger than the 16 KiB IPC
    # contract. Never weaken the IPC bound just to package a real workspace.
    raw = json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    if len(raw.encode()) > MAX_MANIFEST_BYTES:
        raise ValueError('release manifest too large')
    return json.loads(raw)


def tree_digest(files):
    value = manifest_copy(files)
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def safe_relative(value):
    p = Path(value)
    if not isinstance(value, str) or not value or p.is_absolute() or '..' in p.parts or str(p) != value:
        raise ValueError('invalid release relative path')
    if any(part in ('.git', '__pycache__', 'logs', 'models') for part in p.parts):
        raise ValueError('excluded release path')
    if p.name.startswith('.env') or p.name == 'access_token':
        raise ValueError('secret path excluded')
    return p


def file_digest(path, *, max_bytes=MAX_FILE_BYTES):
    if type(max_bytes) is not int or not 1 <= max_bytes <= 512*1024*1024:
        raise ValueError('bounded release file size required')
    path = Path(path)
    before = path.lstat()
    if path.is_symlink() or not path.is_file() or before.st_size > max_bytes:
        raise ValueError('regular bounded release file required')
    hashed=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024),b''):hashed.update(block)
    after = path.lstat()
    if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_size):
        raise ValueError('release file changed during read')
    return hashed.hexdigest()


def verify_tree(root, files, *, max_file_bytes=MAX_FILE_BYTES):
    root = Path(root).resolve()
    errors = {}
    for name, expected in files.items():
        try:
            path = root/safe_relative(name)
            if not path.resolve().is_relative_to(root): raise ValueError('outside release')
            # Disallow symlink ancestors, not just the final path.
            if any(parent.is_symlink() for parent in [path, *list(path.parents)[:len(Path(name).parts)-1]]):
                raise ValueError('release symlink')
            if file_digest(path,max_bytes=max_file_bytes) != expected: errors[name] = 'digest_mismatch'
        except (ValueError, OSError): errors[name] = 'unreadable_or_unsafe'
    return {'verified': not errors, 'errors': errors, 'scope': 'manifest_listed_files',
            'loaded_processes_verified': False}


def seal_directories(root):
    """Seal only a newly owned source tree, not a mutable development tree."""
    root=Path(root)
    directories=[root,*[p for p in root.rglob('*') if p.is_dir()]]
    if any(p.is_symlink() for p in directories):raise ValueError('regular source directories required')
    for directory in sorted(directories,key=lambda p:len(p.parts),reverse=True):
        directory.chmod(directory.stat().st_mode&0o777&~0o222)


def package_source(root, destination, names):
    root, destination = Path(root).resolve(), Path(destination).absolute()
    if destination.exists(): raise ValueError('new destination required')
    if destination.resolve().is_relative_to(root): raise ValueError('release must be outside mutable workspace')
    names = sorted(set(names))
    if not names: raise ValueError('empty source snapshot')
    if len(names) > 10000: raise ValueError('source list too large')
    expected = {}
    for name in names:
        path = root/safe_relative(name)
        if not path.resolve().is_relative_to(root): raise ValueError('outside source root')
        expected[name] = file_digest(path)
    destination.mkdir(mode=0o700, parents=False)
    try:
        source = destination/'source'; source.mkdir()
        for name in names:
            target = source/name; target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root/name, target)
            os.chmod(target, 0o400)
        if not verify_tree(source, expected)['verified']:
            raise ValueError('copied snapshot differs')
        # File-only sealing still lets ordinary Python imports add bytecode.
        # Keep build output in its separate prefix and prohibit new source
        # directory entries as well as modifications of existing source files.
        seal_directories(source)
        manifest = dict(schema_version=1, release_id=tree_digest(expected), source_files=expected,
                        source_tree_digest=tree_digest(expected), installed_tree_digest=None,
                        interface_versions={'task': 1, 'localization_context': 1, 'lease': 1,
                                            'authority_ipc_manager': 2, 'velocity_observation': 1,
                                            'executor_health': 2, 'navigation_observation': 1},
                        validation_level='source_snapshot_only', hardware_verified=False,
                        motion_enabled=False, firmware_version='unknown', created_unix_s=time.time())
        with (destination/'manifest.json').open('x') as stream:
            json.dump(manifest, stream, sort_keys=True, indent=2, allow_nan=False)
            stream.flush(); os.fsync(stream.fileno())
        return manifest
    except BaseException:
        # Keep partial evidence for review; never delete an unknown directory.
        (destination/'PACKAGING_INCOMPLETE').touch(exist_ok=True)
        raise


class LoadedComponents:
    def __init__(self, manifest, expected_components):
        self.manifest = manifest_copy(manifest)
        if type(self.manifest.get('schema_version')) is not int or self.manifest['schema_version'] != 1:
            raise ValueError('unsupported manifest schema')
        self.expected = frozenset(identifier(name) for name in expected_components)
        self.rows = {}

    def register(self, component, *, release_id, instance_id, config_digest, attestation):
        identifier(component); identifier(instance_id); identifier(config_digest)
        if component not in self.expected or release_id != self.manifest['release_id']:
            raise AuthorityError('RELEASE_MISMATCH')
        if attestation not in ('component_self_reported', 'launcher_attested'):
            raise ValueError('invalid attestation scope')
        if component in self.rows and self.rows[component]['instance_id'] != instance_id:
            raise AuthorityError('COMPONENT_INSTANCE_CONFLICT')
        self.rows[component] = dict(release_id=release_id, instance_id=instance_id,
                                    config_digest=config_digest, attestation=attestation)

    def readiness(self):
        missing = sorted(self.expected-self.rows.keys())
        return dict(registered=not missing, missing=missing, components=json_copy(self.rows),
                    memory_code_verified=False, installed_tree_verified=False,
                    motion_authorized=False)


def rollback_plan(current, target, state_version, *, unresolved_tasks, stopped_verified):
    compatible = state_version in target.get('state_read_versions', [])
    reasons = []
    if unresolved_tasks is not False: reasons.append('UNRESOLVED_TASKS')
    if stopped_verified is not True: reasons.append('STOP_UNVERIFIED')
    if not compatible: reasons.append('STATE_SCHEMA_INCOMPATIBLE')
    return dict(can_prepare=not reasons, reasons=reasons, source_release=current.get('release_id'),
                target_release=target.get('release_id'), activated=False,
                automatic_motion=False, preserve_request_tombstones=True,
                preserve_terminal_markers=True, preserve_ownership=True)
