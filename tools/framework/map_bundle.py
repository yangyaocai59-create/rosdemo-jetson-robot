"""Bounded on-disk localization artifact identity; never proves loaded memory.

A stat/hash/stat snapshot detects ordinary concurrent replacement/writes. It is
not an atomic filesystem snapshot and cannot detect adversarial restore races.
No ROS API or state mutation is used by the worker.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import stat
import threading
import time

import yaml

ARTIFACTS = ('.yaml', '.pgm', '.posegraph', '.data')
MAX_BUNDLE_BYTES = 512 * 1024 * 1024
MAX_YAML_BYTES = 1024 * 1024


class MapBundleError(RuntimeError):
    pass


def digest_from_files(files):
    if not isinstance(files, dict) or set(files) != set(ARTIFACTS):
        raise MapBundleError('complete localization artifact hashes required')
    items=[]
    for ext in ARTIFACTS:
        row=files[ext]
        value=row.get('sha256') if isinstance(row,dict) else None
        if not isinstance(value,str) or re.fullmatch(r'[0-9a-f]{64}',value) is None:
            raise MapBundleError('invalid map artifact hash')
        items.append([ext,value])
    return hashlib.sha256(json.dumps(items,separators=(',',':'),ensure_ascii=True).encode('ascii')).hexdigest()


def receipt_digest(bundle):
    """Validate a prior disk observation, not arbitrary manifest declarations."""
    if (not isinstance(bundle,dict) or bundle.get('source')!='disk_artifact_snapshot'
            or bundle.get('algorithm')!='sha256_manifest_artifacts_v1'):
        raise MapBundleError('disk bundle receipt required')
    digest=digest_from_files(bundle.get('files'))
    if digest!=bundle.get('digest'):
        raise MapBundleError('inconsistent map bundle receipt')
    return digest


def verify_recovery_bundle(result, *, prefix, expected_digest):
    """A previous departure/route requires the same complete disk map version.

    Legacy results lacking this evidence remain readable, but cannot authorize
    reuse of their coordinates. Start a new task after localization instead.
    """
    if not isinstance(result,dict):raise MapBundleError('invalid recovery result')
    previous=result.get('map_prefix')
    if (not isinstance(previous,str) or not previous.startswith('/') or
            Path(previous).resolve()!=Path(prefix).resolve()):
        raise MapBundleError('recovery map prefix differs')
    bundle=result.get('disk_map_bundle')
    digest=receipt_digest(bundle)
    if digest!=expected_digest or result.get('map_sha256')!=bundle['files']['.pgm']['sha256']:
        raise MapBundleError('recovery map bundle differs; start a new localized task')


def _identity(s):
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)


def snapshot(prefix, *, max_bytes=MAX_BUNDLE_BYTES):
    """Hash all four artifacts with bounded memory and verify YAML geometry."""
    if not isinstance(prefix,(str,Path)) or not Path(prefix).is_absolute():
        raise MapBundleError('absolute map prefix required')
    if type(max_bytes) is not int or max_bytes<=0:
        raise MapBundleError('invalid map read limit')
    prefix=Path(prefix);paths={ext:Path(str(prefix)+ext) for ext in ARTIFACTS}
    before={};files={};yaml_bytes=None;total=0
    try:
        for ext,path in paths.items():
            info=path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size<=0:
                raise MapBundleError('map artifact missing, empty or not regular: '+ext)
            before[ext]=_identity(info);total+=info.st_size
        if total>max_bytes or before['.yaml'][2]>MAX_YAML_BYTES:
            raise MapBundleError('map bundle exceeds read limit')
        for ext,path in paths.items():
            # Nonblocking open prevents a replaced FIFO from waiting for a writer.
            fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK)
            with os.fdopen(fd,'rb') as source:
                info=os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or _identity(info)!=before[ext]:
                    raise MapBundleError('map artifact changed before read: '+ext)
                digest=hashlib.sha256();count=0;chunks=[]
                while True:
                    block=source.read(min(1024*1024,info.st_size-count+1))
                    if not block:break
                    count+=len(block)
                    if count>info.st_size:raise MapBundleError('map artifact grew during read: '+ext)
                    digest.update(block)
                    if ext=='.yaml':chunks.append(block)
                if count!=info.st_size or _identity(os.fstat(source.fileno()))!=before[ext]:
                    raise MapBundleError('map artifact changed during read: '+ext)
            files[ext]={'sha256':digest.hexdigest(),'size_bytes':count}
            if ext=='.yaml':yaml_bytes=b''.join(chunks)
        for ext,path in paths.items():
            if _identity(path.stat())!=before[ext]:raise MapBundleError('map bundle changed during snapshot: '+ext)
        metadata=yaml.safe_load(yaml_bytes)
        if not isinstance(metadata,dict):raise MapBundleError('map YAML is not a mapping')
        image=metadata.get('image');resolution=metadata.get('resolution');origin=metadata.get('origin')
        if not isinstance(image,str) or (prefix.parent/image).resolve()!=paths['.pgm'].resolve():
            raise MapBundleError('map YAML references a different image')
        finite=lambda v:type(v) in (int,float) and math.isfinite(v)
        if not finite(resolution) or resolution<=0 or not isinstance(origin,list) or len(origin)!=3 or not all(finite(v) for v in origin):
            raise MapBundleError('invalid map resolution/origin')
    except MapBundleError:raise
    except (OSError,ValueError,TypeError,OverflowError,yaml.YAMLError) as exc:
        raise MapBundleError('map bundle unavailable or invalid') from exc
    return {'algorithm':'sha256_manifest_artifacts_v1','digest':digest_from_files(files),
            'files':files,'resolution':resolution,'origin':list(origin),
            'source':'disk_artifact_snapshot','live_map_contents_verified':False}


def snapshot_with_spin(prefix, spin, *, expected=None, timeout_s=5., reader=snapshot):
    """Keep caller heartbeat/cancel checks alive during bounded disk sampling.

    Timed-out daemon reads have no ROS/control access, do not retry, and cannot
    publish a late result into the task. An OS-stalled read may outlive timeout.
    """
    if type(timeout_s) not in (int,float) or not math.isfinite(timeout_s) or timeout_s<=0:
        raise MapBundleError('invalid bundle timeout')
    if expected is not None and (not isinstance(expected,str) or re.fullmatch(r'[0-9a-f]{64}',expected) is None):
        raise MapBundleError('invalid expected bundle digest')
    result=queue.Queue(maxsize=1)
    def read():
        try:result.put((True,reader(prefix)))
        except Exception as exc:result.put((False,exc))
    deadline=time.monotonic()+timeout_s
    threading.Thread(target=read,name='localization-map-bundle',daemon=True).start()
    while True:
        if time.monotonic()>=deadline:raise MapBundleError('map bundle snapshot timed out')
        try:ok,value=result.get_nowait()
        except queue.Empty:
            spin(.03);continue
        if not ok:raise MapBundleError('map bundle snapshot unavailable') from value
        if expected is not None and value['digest']!=expected:raise MapBundleError('map bundle differs from task context')
        return value
