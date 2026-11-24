"""Offline restoration of pinned upstream trees into a new release directory.

Only existing local object caches are read. Temporary clones/indexes are owned
by this operation; original checkouts/indexes, network, commits and deployment
are untouched. The copied tree includes licenses and executable source modes.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from framework.installed_release import save_manifest
from framework.release_manifest import file_digest,manifest_copy,safe_relative,seal_directories,tree_digest,verify_tree

# Pinned upstream trees include two documentation GIFs (largest about 38 MB).
# Keep the normal workspace/IPC bounds unchanged and stream these files.
MAX_DEPENDENCY_FILE_BYTES=64*1024*1024

def locked_repositories(root):
    root=Path(root).resolve();manifest=json.loads((root/'manifest.json').read_text())
    name='dependencies/lock.json'
    if name not in manifest['source_files']:return [],None
    lock=root/'source'/name
    if file_digest(lock)!=manifest['source_files'][name]:raise ValueError('dependency lock changed')
    value=manifest_copy(json.loads(lock.read_text()))
    if (type(value.get('schema_version')) is not int or value['schema_version']!=1
            or not isinstance(value.get('repositories'),list) or len(value['repositories'])>16):
        raise ValueError('bounded dependency lock required')
    seen=set()
    for row in value['repositories']:
        if not isinstance(row,dict) or set(row)!={'name','path','url','commit','patch','patch_sha256','patched_tree'}:
            raise ValueError('unsupported locked repository')
        if not isinstance(row['name'],str) or re.fullmatch('[a-z][a-z0-9_]{0,63}',row['name']) is None:
            raise ValueError('invalid locked dependency name')
        if row['name'] in seen or row['path']!='src/'+row['name']:raise ValueError('ambiguous dependency path')
        seen.add(row['name'])
        for key,size in (('commit',40),('patched_tree',40),('patch_sha256',64)):
            if not isinstance(row[key],str) or re.fullmatch('[0-9a-f]{'+str(size)+'}',row[key]) is None:
                raise ValueError('invalid locked dependency digest')
        patch=root/'source'/safe_relative(row['patch'])
        if row['patch'] not in manifest['source_files'] or file_digest(patch)!=row['patch_sha256']:
            raise ValueError('locked dependency patch mismatch')
    return value['repositories'],manifest['source_files'][name]


def _git(path,*args):
    return subprocess.check_output(['git','-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false',
        '-C',str(path),*args],stderr=subprocess.DEVNULL,timeout=60)


def stage_dependencies(directory,cache_root):
    root=Path(directory).resolve();cache=Path(cache_root).resolve()
    rows,lock_digest=locked_repositories(root)
    if not rows:return verify_dependencies(root)
    target=root/'dependency_sources'
    if target.exists() or (root/'dependency_receipt.json').exists():
        raise ValueError('new dependency staging destination required')
    target.mkdir(mode=0o700);files={}
    try:
        for row in rows:
            original=cache/row['path']
            if original.is_symlink() or not original.is_dir():raise ValueError('missing local pinned dependency cache')
            # Never checkout/apply/add in the user's original dirty clone.
            with tempfile.TemporaryDirectory(prefix='foundation-dependency-') as temporary:
                clone=Path(temporary)/'tree'
                subprocess.run(['git','-c','core.hooksPath=/dev/null','clone','--local','--no-hardlinks',
                    '--no-checkout',str(original),str(clone)],check=True,stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,timeout=60)
                _git(clone,'checkout','--detach',row['commit'])
                patch=root/'source'/row['patch']
                _git(clone,'apply','--index','--check',str(patch))
                _git(clone,'apply','--index',str(patch))
                if _git(clone,'write-tree').decode().strip()!=row['patched_tree']:
                    raise ValueError('restored upstream patched tree differs from lock')
                _git(clone,'diff','--exit-code')
                names=_git(clone,'ls-files','-z').split(b'\0')
                for raw in names:
                    if not raw:continue
                    relative=safe_relative(raw.decode('utf-8'));source=clone/relative
                    if source.is_symlink():raise ValueError('upstream source symlink not supported')
                    hashed=file_digest(source,max_bytes=MAX_DEPENDENCY_FILE_BYTES)
                    name=row['name']+'/'+str(relative);destination=target/name
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(source,destination)
                    mode=0o400|(source.stat().st_mode&0o111)
                    destination.chmod(mode)
                    if file_digest(destination,max_bytes=MAX_DEPENDENCY_FILE_BYTES)!=hashed:
                        raise ValueError('upstream source copy changed')
                    files[name]=dict(sha256=hashed,mode=mode)
                    if len(files)>20000:raise ValueError('upstream source inventory capacity exceeded')
                _git(clone,'diff','--exit-code')
        manifest=json.loads((root/'manifest.json').read_text())
        receipt=dict(schema_version=1,source_release_id=manifest['release_id'],lock_sha256=lock_digest,
            repositories=rows,files=files,tree_digest=tree_digest(files),network_used=False,
            original_checkouts_modified=False,motion_authorized=False)
        seal_directories(target)
        save_manifest(root/'dependency_receipt.json',receipt)
        return verify_dependencies(root)
    except BaseException:
        (root/'DEPENDENCY_STAGING_INCOMPLETE').touch(exist_ok=True)
        raise


def verify_dependencies(directory):
    root=Path(directory).resolve();rows,lock_digest=locked_repositories(root)
    if not rows:
        if any((root/name).exists() for name in ('dependency_receipt.json','DEPENDENCY_STAGING_INCOMPLETE')):
            raise ValueError('unexpected dependency staging state without locked repositories')
        return dict(verified=True,tree_digest=None,paths=[],repositories=[])
    receipt=manifest_copy(json.loads((root/'dependency_receipt.json').read_text()))
    source_manifest=json.loads((root/'manifest.json').read_text())
    files=receipt.get('files')
    if (type(receipt.get('schema_version')) is not int or receipt['schema_version']!=1
            or receipt.get('source_release_id')!=source_manifest['release_id']
            or receipt.get('lock_sha256')!=lock_digest or receipt.get('repositories')!=rows
            or receipt.get('network_used') is not False or receipt.get('original_checkouts_modified') is not False
            or receipt.get('motion_authorized') is not False
            or not isinstance(files,dict) or not files or tree_digest(files)!=receipt.get('tree_digest')
            or (root/'DEPENDENCY_STAGING_INCOMPLETE').exists()):
        raise ValueError('pinned dependency receipt incomplete or changed')
    target=root/'dependency_sources'
    if target.is_symlink() or not target.is_dir():raise ValueError('regular dependency source directory required')
    if any(p.stat().st_mode&0o222 for p in [target,*[p for p in target.rglob('*') if p.is_dir()]]):
        raise ValueError('read-only pinned dependency directories required')
    expected_names={row['name'] for row in rows}
    if any(not isinstance(name,str) or name.split('/')[0] not in expected_names for name in files):
        raise ValueError('dependency source is outside locked repositories')
    actual={str(p.relative_to(target)) for p in target.rglob('*') if not p.is_dir() or p.is_symlink()}
    if actual!=set(files):raise ValueError('pinned dependency files changed')
    checked=verify_tree(target,{name:info['sha256'] for name,info in files.items()},
                        max_file_bytes=MAX_DEPENDENCY_FILE_BYTES)
    if not checked['verified']:raise ValueError('pinned dependency source digest mismatch')
    for name,info in files.items():
        mode=(target/name).stat().st_mode&0o777
        if mode&0o222 or mode!=info['mode']:raise ValueError('pinned dependency source modes changed')
    paths=[str(target/row['name']) for row in rows]
    return dict(verified=True,tree_digest=receipt['tree_digest'],paths=paths,
                repositories=[dict(name=r['name'],commit=r['commit'],patched_tree=r['patched_tree']) for r in rows])
