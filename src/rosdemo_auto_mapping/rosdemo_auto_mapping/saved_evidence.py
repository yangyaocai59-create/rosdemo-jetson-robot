"""Bounded saved-map/pose evidence shared by resume and stationary reload.

Disk evidence only: no ROS initialization, pose overwrite, map loading or motion.
Explicit checks remain active under Python -O; truthy strings are not facts.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import stat

MAP_EXTENSIONS=('.yaml','.pgm','.posegraph','.data')
MAX_METADATA_BYTES=8*1024*1024
MAX_MAP_FILE_BYTES=128*1024*1024


def _object(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise ValueError('duplicate saved metadata key')
        value[key]=item
    return value


def _constant(value):
    raise ValueError('non-finite saved metadata value')


def load_saved_metadata(source):
    source=Path(source).expanduser().resolve()
    before=source.stat()
    if not stat.S_ISREG(before.st_mode) or not 0<before.st_size<=MAX_METADATA_BYTES:
        raise ValueError('Saved metadata must be a bounded regular JSON file')
    with source.open('rb') as stream:content=stream.read(MAX_METADATA_BYTES+1)
    if len(content)>MAX_METADATA_BYTES:raise ValueError('Saved metadata exceeds size bound')
    try:value=json.loads(content,object_pairs_hook=_object,parse_constant=_constant)
    except (ValueError,RecursionError) as exc:raise ValueError('Saved metadata is not a valid JSON object') from exc
    after=source.stat()
    if _identity(before)!=_identity(after) or not isinstance(value,dict):
        raise ValueError('Saved metadata changed or is not a JSON object')
    return value


def _identity(value):
    return (value.st_dev,value.st_ino,value.st_mode,value.st_size,value.st_mtime_ns,value.st_ctime_ns)


def verify_map_files(saved):
    if not isinstance(saved,dict) or not isinstance(saved.get('files'),dict):
        raise ValueError('Saved map missing or changed: file evidence is absent')
    name=saved.get('map_prefix')
    if not isinstance(name,str) or not name or not Path(name).is_absolute():
        raise ValueError('Saved map prefix must be absolute')
    observations=[]
    for extension in MAP_EXTENSIONS:
        path=Path(name+extension);row=saved['files'].get(extension)
        try:
            before=path.lstat()
            if (not stat.S_ISREG(before.st_mode) or not 0<before.st_size<=MAX_MAP_FILE_BYTES
                    or not isinstance(row,dict) or not isinstance(row.get('sha256'),str)
                    or re.fullmatch('[0-9a-f]{64}',row['sha256']) is None):
                raise ValueError('regular bounded file and exact SHA256 required')
            if 'bytes' in row and (type(row['bytes']) is not int or row['bytes']!=before.st_size):
                raise ValueError('saved map size differs')
            digest=hashlib.sha256()
            total=0
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):
                    total+=len(block)
                    if total>before.st_size or total>MAX_MAP_FILE_BYTES:raise ValueError('saved map grew during verification')
                    digest.update(block)
            if digest.hexdigest()!=row['sha256']:raise ValueError('saved map digest differs')
            observations.append((path,_identity(before)))
        except (OSError,ValueError) as exc:
            raise ValueError('Saved map missing or changed: '+str(path)) from exc
    # Detect changes to an earlier member while the rest of the bundle was read.
    for path,identity in observations:
        try:
            if _identity(path.lstat())!=identity:raise ValueError('file identity changed')
        except (OSError,ValueError) as exc:raise ValueError('Saved map missing or changed during verification: '+str(path)) from exc
    return name


def finite_pose(value,label='Initial pose'):
    if (not isinstance(value,(list,tuple)) or len(value)!=3
            or any(type(v) not in (int,float) or not math.isfinite(v) for v in value)):
        raise ValueError(label+' must contain finite x, y, yaw (radians)')
    return list(value)


def resume_pose(saved,same_pose,initial_pose):
    if type(same_pose) is not bool:raise ValueError('Same-pose confirmation must be an explicit boolean')
    if same_pose and initial_pose is not None:raise ValueError('Choose only one initial-pose method')
    if same_pose:
        if saved.get('pose_fresh_at_save') is not True or saved.get('last_pose') is None:
            raise ValueError('Saved pose was not fresh; provide an explicit initial pose')
        pose=saved['last_pose']
    else:pose=initial_pose
    return finite_pose(pose)
