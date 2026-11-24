"""Context-bound observation and saved-photo adapters; no ROS or movement.

The caller owns the trusted live provider, clock domain and cancellation of any
capture subprocess. A stored observation is only a short-lived per-task hint.
"""
import hashlib
import json
import math
from pathlib import Path

from framework.errors import capture_error
from skills.read_only_adapters import _result
from observation_decision import decide
from capture_validation import require_photo
from search_policy import repeated_object,valid_object
from framework.policy import effective_search_policy


def _require_strict(policy):
 # These adapters implement the legacy centred, depth and mapped-position
 # contract. They cannot implement the current two-frame evidence contract.
 # Policy must come from the trusted coordinator, never a task request.
 if effective_search_policy(policy).mode != 'strict':
  raise ValueError('legacy adapters require strict recognition policy')


def _same_context(request,store):
 if request['task_id']!=store.task_id or request['map_revision']!=store.map_revision:
  raise ValueError('task or map mismatch')


def bound_observation_adapter(provider,store,*,policy=None):
 _require_strict(policy)
 def run(request,cancel):
  _same_context(request,store)
  if request['typed_parameters']['target']!=store.target:raise ValueError('target mismatch')
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  data=provider(request['typed_parameters'],cancel)
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  if not isinstance(data,dict):store.invalidate();raise ValueError('observation input invalid')
  candidate=data.get('candidate')
  try:
   frame_stamp=data.get('frame_stamp_ns');now=store.wall_ns()
   if type(frame_stamp) is not int or not 0<=now-frame_stamp<=1_000_000_000:raise ValueError('frame timestamp invalid')
   if candidate is not None and candidate.get('stamp_ns')!=frame_stamp:raise ValueError('candidate frame mismatch')
   frames=data.get('confirmation_frames',[])
   confirmed=False
   if candidate is not None and isinstance(frames,list) and 0<len(frames)<=200:
    if all(isinstance(frame,dict) and type(frame.get('stamp_ns')) is int for frame in frames):
     latest=max(frames,key=lambda frame:frame['stamp_ns'])
     item=valid_object(latest,store.wall_ns(),store.target)
     confirmed=(latest['stamp_ns']==candidate['stamp_ns'] and item is not None
                and item.get('box_xyxy')==candidate.get('box_xyxy')
                and repeated_object(frames,store.wall_ns(),store.target))
   decision=decide(candidate,data.get('camera'),confirmed,
                   data['attempt'],data['elapsed_s'],data['max_seconds'])
   if decision['decision'] in ('center','capture'):
    entry=store.put(data.get('observation'),candidate,decision)
    obs=entry['observation']
   else:
    store.invalidate(data.get('frame_stamp_ns'));obs=None
   return _result(request,'succeeded','OBSERVATION_DECIDED',
                  {'decision':decision['decision'],'confirmed':decision['confirmed'],
                   'reason':decision.get('reason'),'observation':obs})
  except Exception:
   store.invalidate()
   raise
 return run


def _finite(value):return type(value) in (int,float) and math.isfinite(value)


def bound_center_adapter(center,store,*,policy=None):
 """Invalidate the pre-turn observation before invoking a trusted motion adapter."""
 _require_strict(policy)
 def run(request,cancel):
  _same_context(request,store);obs_id=request['typed_parameters']['observation_id']
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  entry=store.get(obs_id)
  if entry['decision']['decision']!='center':raise ValueError('observation does not request centering')
  store.invalidate(entry['observation']['source_stamp_ns'])
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  # This callback must use existing navigation ownership and check cancellation;
  # this wrapper has no authority to create a speed publisher or bypass gates.
  return center(request,cancel)
 return run


def _read_photo(directory,root,cancel):
 root=Path(root).resolve(strict=True);directory=Path(directory).resolve(strict=True)
 if not directory.is_relative_to(root) or not directory.is_dir():raise capture_error('PHOTO_PATH_INVALID','Photo is outside output root')
 metadata_path=directory/'metadata.json'
 if metadata_path.is_symlink() or not metadata_path.is_file() or metadata_path.stat().st_size>262144:
  raise capture_error('PHOTO_METADATA_INVALID','Photo metadata missing or too large')
 try:metadata=json.loads(metadata_path.read_text())
 except (OSError,ValueError,UnicodeError) as exc:raise capture_error('PHOTO_METADATA_INVALID','Photo metadata unreadable') from exc
 if not isinstance(metadata,dict):raise capture_error('PHOTO_METADATA_INVALID','Photo metadata invalid')
 files=metadata.get('files')
 if not isinstance(files,dict):raise capture_error('PHOTO_FILE_INVALID','Photo file manifest missing')
 for name in ('color.png','detected.png','aligned_depth_mm.png'):
  if cancel.is_set():return None
  info=files.get(name);path=directory/name
  if not isinstance(info,dict) or path.is_symlink() or not path.is_file():raise capture_error('PHOTO_FILE_INVALID','Photo file missing')
  size=path.stat().st_size
  if not 0<size<=32*1024*1024 or type(info.get('bytes')) is not int or size!=info['bytes']:
   raise capture_error('PHOTO_FILE_INVALID','Photo file size mismatch')
  digest=hashlib.sha256()
  with path.open('rb') as stream:
   for block in iter(lambda:stream.read(65536),b''):
    if cancel.is_set():return None
    digest.update(block)
  if digest.hexdigest()!=info.get('sha256'):raise capture_error('PHOTO_FILE_INVALID','Photo file digest mismatch')
 return metadata


def bound_photo_adapter(provider,store,output_root,*,policy=None):
 """Validate files written by a cancellable provider; never launch a process."""
 _require_strict(policy)
 def run(request,cancel):
  _same_context(request,store);obs_id=request['typed_parameters']['observation_id']
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  try:first=store.get(obs_id,require_capture=True)
  except ValueError as exc:raise capture_error('OBSERVATION_UNAVAILABLE','Confirmed observation unavailable') from exc
  directory=provider(obs_id,cancel)
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  try:metadata=_read_photo(directory,output_root,cancel)
  except OSError as exc:raise capture_error('PHOTO_FILE_INVALID','Photo file unavailable') from exc
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  try:current=store.get(obs_id,require_capture=True,check_age=False)
  except ValueError as exc:raise capture_error('OBSERVATION_CHANGED','Current observation changed during capture') from exc
  if current!=first:raise capture_error('OBSERVATION_CHANGED','Current observation changed during capture')
  obs=first['observation'];stamp=metadata.get('source_stamp_ns');det=metadata.get('detections') or {}
  if type(stamp) is not int or stamp<obs['source_stamp_ns'] or not isinstance(det,dict) or type(det.get('stamp_ns')) is not int or det['stamp_ns']<obs['source_stamp_ns']:
   raise capture_error('PHOTO_TIMESTAMP_INVALID','Photo or detection predates observation')
  if metadata.get('frame_id')!=obs['frame_id']:raise capture_error('PHOTO_FRAME_MISMATCH','Photo frame mismatch')
  position=metadata.get('map_target_position');pose=metadata.get('robot_pose')
  if (not isinstance(position,dict) or position.get('frame_id')!='map'
      or not all(_finite(position.get(k)) for k in ('x_m','y_m','z_m'))
      or not isinstance(pose,dict) or pose.get('frame_id')!='map'
      or not all(_finite(pose.get(k)) for k in ('x_m','y_m','z_m'))):
   raise capture_error('PHOTO_POSITION_INVALID','Photo map position or robot pose invalid')
  validated=require_photo(metadata,store.target,store.wall_ns())
  if cancel.is_set():return _result(request,'cancelled','CANCELLED')
  try:store.consume(obs_id,first)
  except ValueError as exc:raise capture_error('OBSERVATION_CHANGED','Current observation changed during capture') from exc
  return _result(request,'succeeded','PHOTO_VALIDATED',
                 {'observation_id':obs_id,'photo_validated':True,'photo_validation':validated})
 return run
