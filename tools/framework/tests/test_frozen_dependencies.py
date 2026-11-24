"""Pinned offline restoration, missing dependency and changed-artifact rejection."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace as S
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework import frozen_dependencies as deps
from framework.frozen_build import build_plan
from framework.release_manifest import package_source,file_digest,verify_tree


def release(tmp_path):
    mutable=tmp_path/'mutable';(mutable/'src/pkg').mkdir(parents=True)
    (mutable/'src/pkg/package.xml').write_text('<package><name>pkg</name></package>')
    patch=mutable/'dependencies/upstream.patch';patch.parent.mkdir()
    patch.write_text('fixture patch, never applied to a real checkout\n')
    row=dict(name='upstream',path='src/upstream',url='https://invalid.example/unused',commit='a'*40,
             patch='dependencies/upstream.patch',patch_sha256=hashlib.sha256(patch.read_bytes()).hexdigest(),
             patched_tree='b'*40)
    (mutable/'dependencies/lock.json').write_text(json.dumps(dict(schema_version=1,repositories=[row])))
    root=tmp_path/'frozen'
    package_source(mutable,root,['src/pkg/package.xml','dependencies/lock.json',row['patch']])
    cache=tmp_path/'cache';(cache/'src/upstream').mkdir(parents=True)
    (cache/'src/upstream/local-changes.txt').write_text('keep original dirty tree')
    return root,cache


def fake_cache(monkeypatch,*,wrong_tree=False):
    calls=[]
    def clone(command,**kwargs):
        assert command[:5]==['git','-c','core.hooksPath=/dev/null','clone','--local']
        assert '--no-hardlinks' in command and '--no-checkout' in command
        folder=Path(command[-1]);folder.mkdir()
        (folder/'package.xml').write_text('<package><name>upstream</name></package>')
        (folder/'LICENSE').write_text('license fixture')
        (folder/'generate.sh').write_text('#!/bin/sh\nexit 0\n');(folder/'generate.sh').chmod(0o755)
        return S(returncode=0)
    def git(folder,*args):
        assert folder.name=='tree' and folder.parent.name.startswith('foundation-dependency-')
        calls.append(args)
        if args==('write-tree',):return (('c' if wrong_tree else 'b')*40+'\n').encode()
        if args==('ls-files','-z'):return b'package.xml\0LICENSE\0generate.sh\0'
        return b''
    monkeypatch.setattr(deps.subprocess,'run',clone)
    monkeypatch.setattr(deps,'_git',git)
    return calls


def test_missing_upstream_cannot_silently_use_the_system_underlay(tmp_path):
    root,_=release(tmp_path)
    with pytest.raises(FileNotFoundError):build_plan(root)
    assert not (root/'build_receipt.json').exists()


def test_offline_staging_uses_a_new_owned_tree_and_build_includes_it(tmp_path,monkeypatch):
    root,cache=release(tmp_path);calls=fake_cache(monkeypatch)
    result=deps.stage_dependencies(root,cache)
    assert result['verified'] and result['paths']==[str(root/'dependency_sources/upstream')]
    assert (cache/'src/upstream/local-changes.txt').read_text()=='keep original dirty tree'
    assert any(c[:3]==('apply','--index','--check') for c in calls)
    plan=build_plan(root)
    assert plan['packages']==['pkg','upstream'] and result['paths'][0] in plan['command']
    assert (root/'dependency_sources/upstream/LICENSE').read_text()=='license fixture'
    assert (root/'dependency_sources/upstream/generate.sh').stat().st_mode&0o777==0o511
    with pytest.raises(ValueError,match='new dependency'):deps.stage_dependencies(root,cache)


@pytest.mark.parametrize('change',('content','extra','writable','directory_writable','symlink','receipt'))
def test_changed_dependency_cannot_be_reused_for_build_or_inspection(tmp_path,monkeypatch,change):
    root,cache=release(tmp_path);fake_cache(monkeypatch);deps.stage_dependencies(root,cache)
    file=root/'dependency_sources/upstream/LICENSE'
    if change in ('extra','symlink'):file.parent.chmod(0o700)
    if change=='content':file.chmod(0o600);file.write_text('changed');file.chmod(0o400)
    elif change=='extra':(file.parent/'extra').touch()
    elif change=='writable':file.chmod(0o600)
    elif change=='directory_writable':file.parent.chmod(0o700)
    elif change=='symlink':file.unlink();file.symlink_to('/etc/hostname')
    else:
        receipt=root/'dependency_receipt.json';value=json.loads(receipt.read_text())
        value['lock_sha256']='0'*64;receipt.write_text(json.dumps(value))
    if change in ('extra','symlink'):file.parent.chmod(0o500)
    with pytest.raises(ValueError):build_plan(root)


def test_wrong_patched_tree_is_preserved_as_failure_without_mutating_the_original(tmp_path,monkeypatch):
    root,cache=release(tmp_path);fake_cache(monkeypatch,wrong_tree=True)
    with pytest.raises(ValueError,match='patched tree'):deps.stage_dependencies(root,cache)
    assert (root/'DEPENDENCY_STAGING_INCOMPLETE').exists()
    assert not (root/'dependency_receipt.json').exists()
    assert (cache/'src/upstream/local-changes.txt').read_text()=='keep original dirty tree'
    with pytest.raises(ValueError,match='new dependency'):deps.stage_dependencies(root,cache)


def test_larger_dependency_files_do_not_relax_normal_source_bounds(tmp_path):
    p=tmp_path/'large';p.write_bytes(b'example bounded content')
    with pytest.raises(ValueError):file_digest(p,max_bytes=8)
    hashed=file_digest(p,max_bytes=64)
    assert verify_tree(tmp_path,{'large':hashed},max_file_bytes=64)['verified']
    assert not verify_tree(tmp_path,{'large':hashed},max_file_bytes=8)['verified']
