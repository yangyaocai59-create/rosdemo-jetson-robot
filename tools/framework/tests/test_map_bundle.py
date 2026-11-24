"""Artifact mutation, YAML geometry, I/O limits and caller responsiveness."""
import copy
import hashlib
import os
import sys
import threading
import time
from pathlib import Path

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.map_bundle import (ARTIFACTS,MapBundleError,snapshot,snapshot_with_spin,digest_from_files)
from framework.world import manifest_revision
from framework.readiness import map_identity_issue


def bundle(tmp_path):
    prefix=tmp_path/'map'
    Path(str(prefix)+'.yaml').write_text('image: map.pgm\nresolution: 0.05\norigin: [0, 0, 0]\n')
    for ext in ARTIFACTS[1:]:Path(str(prefix)+ext).write_bytes(b'fixture '+ext.encode())
    return prefix


def test_snapshot_matches_manifest_algorithm_without_claiming_loaded_memory(tmp_path):
    result=snapshot(bundle(tmp_path))
    assert result['digest']==manifest_revision(result['files'])['digest']
    assert result['source']=='disk_artifact_snapshot' and not result['live_map_contents_verified']
    assert result['resolution']==.05 and result['origin']==[0,0,0]


@pytest.mark.parametrize('ext',ARTIFACTS)
def test_each_artifact_change_invalidates_prior_revision(tmp_path,ext):
    prefix=bundle(tmp_path);old=snapshot(prefix)
    with Path(str(prefix)+ext).open('ab') as f:f.write(b'\n# changed')
    assert snapshot(prefix)['digest']!=old['digest']
    with pytest.raises(MapBundleError,match='differs'):
        snapshot_with_spin(prefix,lambda _:time.sleep(.001),expected=old['digest'])


@pytest.mark.parametrize('text',[
    'image: other.pgm\nresolution: 0.05\norigin: [0, 0, 0]',
    'image: map.pgm\nresolution: 0\norigin: [0, 0, 0]',
    'image: map.pgm\nresolution: .nan\norigin: [0, 0, 0]',
    'image: map.pgm\nresolution: true\norigin: [0, 0, 0]',
    'image: map.pgm\nresolution: 0.05\norigin: [0, 0]',
    'image: map.pgm\nresolution: 0.05\norigin: [0, .inf, 0]',
    '[]', 'invalid: [',
])
def test_invalid_geometry_or_wrong_image_rejected(tmp_path,text):
    prefix=bundle(tmp_path);Path(str(prefix)+'.yaml').write_text(text)
    with pytest.raises(MapBundleError):snapshot(prefix)


@pytest.mark.parametrize('kind',['missing','empty','directory','fifo'])
def test_incomplete_bundle_cannot_look_ready(tmp_path,kind):
    prefix=bundle(tmp_path);path=Path(str(prefix)+'.data');path.unlink()
    if kind=='empty':path.touch()
    if kind=='directory':path.mkdir()
    if kind=='fifo':os.mkfifo(path)
    with pytest.raises(MapBundleError):snapshot(prefix)


def test_size_limit_applies_before_hashing(tmp_path):
    prefix=bundle(tmp_path)
    with pytest.raises(MapBundleError,match='limit'):snapshot(prefix,max_bytes=1)


def test_replacement_after_hash_is_rejected(tmp_path,monkeypatch):
    prefix=bundle(tmp_path);original=os.fstat;calls=[0]
    def replace_after_read(fd):
        info=original(fd);calls[0]+=1
        if calls[0]==8:
            other=tmp_path/'replacement';other.write_bytes(b'changed')
            other.replace(Path(str(prefix)+'.pgm'))
        return info
    monkeypatch.setattr(os,'fstat',replace_after_read)
    with pytest.raises(MapBundleError,match='changed during snapshot'):snapshot(prefix)


def test_timeout_does_not_block_caller_or_accept_late_worker_result():
    release=threading.Event();spins=[]
    def blocked(_):release.wait(1);return {'digest':'a'*64}
    try:
        with pytest.raises(MapBundleError,match='timed out'):
            snapshot_with_spin('/unused',lambda _: (spins.append(1),time.sleep(.001)),timeout_s=.03,reader=blocked)
        assert len(spins)>1
    finally:release.set()


def test_safety_exception_from_caller_propagates_unchanged():
    release=threading.Event()
    class Stopped(Exception):pass
    def blocked(_):release.wait(1);return {}
    def spin(_):raise Stopped()
    try:
        with pytest.raises(Stopped):snapshot_with_spin('/unused',spin,reader=blocked)
    finally:release.set()


def test_selected_yaml_change_fails_even_when_pgm_is_identical(tmp_path):
    prefix=bundle(tmp_path);old=snapshot(prefix)
    selected={'map_prefix':str(prefix),'sha256':old['files']['.pgm']['sha256'],'files':old['files']}
    loaded={'prefix':str(prefix),'mode':'localization','sha256':selected['sha256'],'disk_bundle':old}
    assert map_identity_issue(selected,loaded) is None
    Path(str(prefix)+'.yaml').write_text('image: map.pgm\nresolution: 0.1\norigin: [0, 0, 0]')
    loaded['disk_bundle']=snapshot(prefix)
    assert map_identity_issue(selected,loaded) is not None
    loaded.pop('disk_bundle')
    assert map_identity_issue(selected,loaded) is not None


def test_world_snapshot_does_not_call_changed_yaml_a_map_match(tmp_path):
    import json
    from framework.world import snapshot as world_snapshot
    prefix=bundle(tmp_path);original=snapshot(prefix)
    folder=tmp_path/'selected';folder.mkdir()
    (folder/'environment.json').write_text(json.dumps({'map_prefix':str(prefix)}))
    (folder/'manifest.json').write_text(json.dumps({'files':original['files']}))
    pointer=tmp_path/'search_environments';pointer.mkdir();(pointer/'active.txt').write_text(str(folder))
    check={'checked_unix_s':time.time(),'loaded_map':{'prefix':str(prefix),'mode':'localization',
           'sha256':original['files']['.pgm']['sha256'],'disk_bundle':original}}
    state=world_snapshot(tmp_path,check=check)
    assert state['map_identity_matches'] is True
    assert state['map_identity_evidence']['full_disk_bundle_compared'] is True
    Path(str(prefix)+'.yaml').write_text('image: map.pgm\nresolution: 0.1\norigin: [0, 0, 0]')
    check['loaded_map']['disk_bundle']=snapshot(prefix)
    state=world_snapshot(tmp_path,check=check)
    assert state['map_identity_matches'] is False
    assert state['map_identity_evidence']['disk_bundle']['status']=='mismatch'
    check['loaded_map']['disk_bundle']={}
    assert world_snapshot(tmp_path,check=check)['map_identity_matches'] is None


@pytest.mark.parametrize('change',['none','yaml','missing','corrupt','prefix','pgm'])
def test_recovery_coordinates_require_same_complete_map(tmp_path,change):
    from framework.map_bundle import verify_recovery_bundle
    prefix=bundle(tmp_path);observed=snapshot(prefix)
    result={'map_prefix':str(prefix),'map_sha256':observed['files']['.pgm']['sha256'],
            'disk_map_bundle':copy.deepcopy(observed)}
    if change=='yaml':
        Path(str(prefix)+'.yaml').write_text('image: map.pgm\nresolution: 0.1\norigin: [0, 0, 0]')
        observed=snapshot(prefix)
    elif change=='missing':result.pop('disk_map_bundle')
    elif change=='corrupt':result['disk_map_bundle']['digest']='0'*64
    elif change=='prefix':result['map_prefix']='/another/map'
    elif change=='pgm':result['map_sha256']='0'*64
    if change=='none':verify_recovery_bundle(result,prefix=prefix,expected_digest=observed['digest'])
    else:
        with pytest.raises(MapBundleError):verify_recovery_bundle(result,prefix=prefix,expected_digest=observed['digest'])
