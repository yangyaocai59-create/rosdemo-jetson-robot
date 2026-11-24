"""Pure file/pose checks, including optimized Python; no ROS/device startup."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import pytest

PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE))
from rosdemo_auto_mapping.saved_evidence import load_saved_metadata,verify_map_files,resume_pose


def saved(tmp_path):
    prefix=tmp_path/'map';files={}
    for ext in ('.yaml','.pgm','.posegraph','.data'):
        content=('fixture '+ext).encode();Path(str(prefix)+ext).write_bytes(content)
        files[ext]={'sha256':hashlib.sha256(content).hexdigest(),'bytes':len(content)}
    value=dict(map_prefix=str(prefix),files=files,pose_fresh_at_save=True,last_pose=[0.,1.,.2])
    source=tmp_path/'saved.json';source.write_text(json.dumps(value))
    return source,value


def test_valid_legacy_hashes_and_explicit_pose_do_not_modify_evidence(tmp_path):
    source,value=saved(tmp_path);before=source.read_bytes()
    assert verify_map_files(load_saved_metadata(source))==value['map_prefix']
    assert resume_pose(value,True,None)==value['last_pose']
    assert resume_pose(value,False,[1.,2.,.3])==[1.,2.,.3]
    for row in value['files'].values():row.pop('bytes')
    verify_map_files(value)
    assert source.read_bytes()==before


@pytest.mark.parametrize('fresh',[None,False,1,'true',[],{}])
def test_truthy_metadata_is_not_a_same_pose_confirmation(tmp_path,fresh):
    _,value=saved(tmp_path);value['pose_fresh_at_save']=fresh
    with pytest.raises(ValueError,match='not fresh'):resume_pose(value,True,None)


@pytest.mark.parametrize('pose',[[True,0.,0.],[0.,0.,float('nan')],[0.,0.,float('inf')],[0.,0.],None])
def test_invalid_pose_is_rejected_without_coordinate_repair(tmp_path,pose):
    _,value=saved(tmp_path)
    with pytest.raises(ValueError,match='finite'):resume_pose(value,False,pose)


def test_confirmation_must_be_boolean_and_unambiguous(tmp_path):
    _,value=saved(tmp_path)
    with pytest.raises(ValueError,match='boolean'):resume_pose(value,1,None)
    with pytest.raises(ValueError,match='one initial-pose'):resume_pose(value,True,[0.,0.,0.])


@pytest.mark.parametrize('raw',['[]','{"x":1,"x":2}','{"x":NaN}','{"x":Infinity}'])
def test_bad_json_evidence_is_rejected(tmp_path,raw):
    path=tmp_path/'saved.json';path.write_text(raw)
    with pytest.raises(ValueError):load_saved_metadata(path)


@pytest.mark.parametrize('kind',['empty','changed','symlink','bad_size','missing'])
def test_all_required_files_are_real_bounded_and_match_saved_hashes(tmp_path,kind):
    _,value=saved(tmp_path);path=Path(value['map_prefix']+'.data')
    if kind=='empty':path.write_bytes(b'')
    elif kind=='changed':path.write_bytes(b'changed')
    elif kind=='symlink':path.unlink();path.symlink_to(Path(value['map_prefix']+'.pgm'))
    elif kind=='bad_size':value['files']['.data']['bytes']=True
    else:path.unlink()
    with pytest.raises(ValueError,match='missing or changed'):verify_map_files(value)


def test_change_to_an_earlier_bundle_member_is_not_missed(tmp_path,monkeypatch):
    _,value=saved(tmp_path);original=Path.open;changed=[]
    def open_file(path,*args,**kwargs):
        if str(path)==value['map_prefix']+'.data' and not changed:
            changed.append(True);Path(value['map_prefix']+'.yaml').write_bytes(b'changed after its hash')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',open_file)
    with pytest.raises(ValueError,match='during verification'):verify_map_files(value)


def test_map_size_and_metadata_size_are_separate_bounds(tmp_path,monkeypatch):
    import rosdemo_auto_mapping.saved_evidence as module
    source,value=saved(tmp_path)
    monkeypatch.setattr(module,'MAX_MAP_FILE_BYTES',4)
    with pytest.raises(ValueError,match='missing or changed'):verify_map_files(value)
    monkeypatch.setattr(module,'MAX_METADATA_BYTES',4)
    with pytest.raises(ValueError,match='bounded'):load_saved_metadata(source)


def test_map_integrity_check_cannot_be_removed_by_python_optimization(tmp_path):
    source,value=saved(tmp_path);Path(value['map_prefix']+'.data').write_bytes(b'damaged')
    code=('import json,sys;sys.path.insert(0,'+repr(str(PACKAGE))+')\n'
          'from rosdemo_auto_mapping.saved_evidence import verify_map_files\n'
          'from pathlib import Path\n'
          'if sys.flags.optimize!=1:raise RuntimeError("optimization not active")\n'
          'try:verify_map_files(json.loads(Path('+repr(str(source))+').read_text()))\n'
          'except ValueError:print("denied")\n'
          'else:raise RuntimeError("damaged map accepted")\n')
    result=subprocess.run([sys.executable,'-I','-O','-c',code],capture_output=True,timeout=5)
    assert result.returncode==0 and result.stdout.strip()==b'denied',result.stderr.decode()
