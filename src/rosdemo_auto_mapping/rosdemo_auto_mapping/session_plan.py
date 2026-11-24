"""Build session artifacts without launching ROS, changing environment or writing files.

Resume validation reads the explicitly supplied saved map. Preparing artifacts
is not permission to move, nor proof of a live Runtime-owned mapping session.
"""
from dataclasses import dataclass
from pathlib import Path
import copy
import hashlib
import json
import math
import os
import re
import yaml
from .core import validate_config, envelope, pose_near, configure_planning_clearance
from .saved_evidence import load_saved_metadata, verify_map_files, resume_pose, finite_pose


@dataclass(frozen=True)
class SessionOptions:
    op: str = 'launch'
    mode: str | None = None
    bounds: list | None = None
    forward: float | None = None
    right: float | None = None
    left: float | None = None
    minutes: float | None = None
    return_to_start: bool | None = None
    resume: Path | None = None
    initial_pose: list | None = None
    same_pose: bool = False
    autostart: bool = False
    real: bool = False


def session_directory(base, name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', name):
        raise ValueError('Session name: letters, numbers, underscores or hyphens, max 80 characters')
    return Path(base) / name


def build_session_plan(a, *, folder, room_config, mapper_config, nav_config,
                       software_versions='', software_manifest=None):
    if not isinstance(a, SessionOptions) or a.op not in ('launch', 'run'):
        raise ValueError('explicit launch/run session options required')
    if any(type(getattr(a, key)) is not bool for key in ('real', 'autostart', 'same_pose')):
        raise ValueError('session switches must be boolean')
    if a.return_to_start is not None and type(a.return_to_start) is not bool:
        raise ValueError('return switch must be boolean')
    if a.mode not in (None, 'room', 'rectangle'):
        raise ValueError('mode must be room or rectangle')
    for key in ('forward', 'right', 'left', 'minutes'):
        value = getattr(a, key)
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(key + ' must be a finite number')
    if a.bounds is not None and (not isinstance(a.bounds, list) or len(a.bounds) != 4):
        raise ValueError('bounds must contain four coordinates')
    a = copy.deepcopy(a)
    folder = Path(folder)
    config=validate_config(copy.deepcopy(room_config))
    corner=a.forward is not None or a.right is not None or a.left is not None
    if corner and (a.forward is None or a.right is None or a.bounds is not None or a.mode=='room'):raise ValueError('--forward and --right must be paired, without --bounds or --mode room')
    if a.mode:config['mode']=a.mode
    if a.mode=='room':config['rectangle_anchor']='map'
    if a.bounds:config.update(rectangle=a.bounds,mode='rectangle',rectangle_anchor='map')
    if corner:config.update(rectangle=[0.,a.forward,-a.right,a.left if a.left is not None else 0.],mode='rectangle',rectangle_anchor='start_corner')
    if a.minutes is not None:config['max_duration_s']=a.minutes*60
    if a.return_to_start is not None:config['auto_return_to_start']=a.return_to_start
    elif a.op=='run':config['auto_return_to_start']=True
    validate_config(config)
    mapper=copy.deepcopy(mapper_config);params=mapper['slam_toolbox']['ros__parameters'];params['resolution']=config['resolution_m']
    # Fresh scans, not synthetic free cells or reduced occupancy confidence.
    # Retain the original min_pass_through/occupancy_threshold and all motion
    # safety gates; permit bounded-rate observation while the robot is stopped.
    params.update(minimum_travel_distance=0.0,minimum_time_interval=1.0/config['stationary_mapping_hz'])
    # Keep the experimental history-clearing renderer disabled for ordinary
    # room missions until its complete acceptance is finished.
    params['occupancy_temporal_clearing']=False
    for key in ['map_file_name','map_start_pose','map_start_at_dock']:params.pop(key,None)
    visited_viewpoints=[];corner_entry_completed=False;original_start_pose=None;resume_stage='mapping';resume_mapping_complete=False;resume_mapping_finish_reason=None;depart_from_home=False
    if a.resume:
        if a.initial_pose is not None and (a.op=='run' or a.autostart):raise ValueError('Use launch without autostart to verify a changed initial pose in RViz, then start explicitly')
        saved=load_saved_metadata(a.resume);prefix=verify_map_files(saved);visited_viewpoints=saved.get('visited_viewpoints',[])
        if not a.same_pose and a.initial_pose is None:raise ValueError('Resume requires confirmed --same-pose or explicit --initial-pose x y yaw')
        pose=resume_pose(saved,a.same_pose,a.initial_pose)
        if config['mode']!=saved['config']['mode'] or (config['mode']=='rectangle' and (config['rectangle']!=saved['config']['rectangle'] or config.get('rectangle_anchor','map')!=saved['config'].get('rectangle_anchor','map'))):raise ValueError('Resume must retain the original map-frame region config; supply its room.yaml')
        if any(config.get(k,0.)!=saved['config'].get(k,0.) for k in ('boundary_overrun_m','planning_boundary_buffer_m')):raise ValueError('Resume must retain saved boundary buffers; supply its room.yaml')
        corner_entry_completed=bool(saved.get('corner_entry_completed',False))
        original_start_pose=saved.get('start_pose')
        if original_start_pose is not None:original_start_pose=finite_pose(original_start_pose,'Saved start pose')
        if config['auto_return_to_start'] and original_start_pose is None:raise ValueError('Saved map lacks a recorded original start pose; use --no-return for manual recovery')
        if saved.get('return_state') in ('PENDING','IN_PROGRESS','FAILED','CANCELLED') and saved.get('mapping_finish_reason'):
            resume_stage='return';resume_mapping_complete=bool(saved.get('mapping_complete',False));resume_mapping_finish_reason=saved['mapping_finish_reason']
        depart_from_home=saved.get('return_state')=='SUCCEEDED' and pose_near(pose,original_start_pose,config['return_xy_tolerance_m'],config['return_yaw_tolerance_rad'])
        params.update(map_file_name=prefix,map_start_pose=pose,map_start_at_dock=False)
    elif a.same_pose or a.initial_pose:raise ValueError('Initial pose options require --resume saved_metadata.json')
    nav=configure_planning_clearance(copy.deepcopy(nav_config),config);nav['controller_server']['ros__parameters']['FollowPath']['desired_linear_vel']=config['linear_speed_m_s'];nav['controller_server']['ros__parameters']['FollowPath']['rotate_to_heading_angular_vel']=config['angular_speed_rad_s']
    smooth=nav['velocity_smoother']['ros__parameters'];smooth['max_velocity'][0]=config['linear_speed_m_s'];smooth['max_velocity'][2]=config['angular_speed_rad_s'];smooth['min_velocity'][2]=-config['angular_speed_rad_s']
    if config['mode']=='rectangle':
        for name in ['global_costmap','local_costmap']:
            v=nav[name][name]['ros__parameters'];v['filters']=['room_keepout'];v['room_keepout']={'plugin':'nav2_costmap_2d::KeepoutFilter','enabled':True,'filter_info_topic':'/auto_mapping/boundary_info','transform_tolerance':.2}
    metadata={'session_directory':str(folder),'real_output':a.real,'starts_paused':True,'fresh_map':not bool(a.resume),'resume_source':str(a.resume) if a.resume else None,'bounds':envelope(config),'rectangle':config['rectangle'] if config['mode']=='rectangle' else None,'rectangle_anchor':config.get('rectangle_anchor','map'),'corner_entry_completed':corner_entry_completed,'user_coordinates':'right=X, forward=Y; ROS x=Y, y=-X','software_versions':software_versions}
    metadata.update(visited_viewpoints=visited_viewpoints,autostart=a.op=='run' or a.autostart,starts_paused=not(a.op=='run' or a.autostart),original_start_pose=original_start_pose,resume_stage=resume_stage,resume_mapping_complete=resume_mapping_complete,resume_mapping_finish_reason=resume_mapping_finish_reason,depart_from_home=depart_from_home)
    metadata['dds_publication_mode']='ASYNCHRONOUS';metadata['dds_publication_mode_is_candidate']=True
    files = {
        'room.yaml': yaml.safe_dump(config, sort_keys=False).encode(),
        'mapper.yaml': yaml.safe_dump(mapper, sort_keys=False).encode(),
        'nav2.yaml': yaml.safe_dump(nav, sort_keys=False).encode(),
        'software_manifest.json': (json.dumps(software_manifest or {}, indent=2, allow_nan=False)+'\n').encode(),
    }
    metadata['artifact_schema_version'] = 1
    metadata['artifact_sha256'] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    files['session.json'] = (json.dumps(metadata, indent=2, allow_nan=False)+'\n').encode()
    return files


ARTIFACT_NAMES = frozenset(('room.yaml', 'mapper.yaml', 'nav2.yaml', 'software_manifest.json', 'session.json'))


def _verify_artifacts(folder, files):
    if not isinstance(files, dict) or set(files) != ARTIFACT_NAMES or any(type(v) is not bytes for v in files.values()):
        raise ValueError('complete fixed session artifact set required')
    metadata = json.loads(files['session.json'])
    expected = {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if name != 'session.json'}
    if (not isinstance(metadata, dict) or type(metadata.get('artifact_schema_version')) is not int
            or metadata['artifact_schema_version'] != 1 or metadata.get('artifact_sha256') != expected):
        raise ValueError('session artifact digest mismatch')
    if metadata.get('session_directory') != str(folder):
        raise ValueError('session directory mismatch')
    return metadata


def load_session_plan(folder, *, allow_legacy=False):
    """Read a bounded snapshot, verify new manifests; never authorize execution.

    Legacy sessions predate digests and are only accepted explicitly. Missing,
    malformed or partially upgraded metadata is not a legacy session. Hashes
    detect accidental edits, not a hostile writer with access to the directory.
    """
    folder = Path(folder)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        def read(name):
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, 'rb') as stream:
                import stat
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError('regular session artifact required')
                data = stream.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                raise ValueError('session artifact too large')
            return data
        files = {'session.json': read('session.json')}
        metadata = json.loads(files['session.json'])
        if not isinstance(metadata, dict):
            raise ValueError('session metadata object required')
        legacy = not ({'artifact_schema_version', 'artifact_sha256'} & metadata.keys())
        if legacy and allow_legacy:
            files['room.yaml'] = read('room.yaml')
            try:
                files['nav2.yaml'] = read('nav2.yaml')
            except FileNotFoundError:
                pass  # Existing diagnostic fixtures have no navigation config.
            return metadata, files
        for name in ARTIFACT_NAMES - {'session.json'}:
            files[name] = read(name)
        return _verify_artifacts(folder, files), files
    finally:
        os.close(directory)


def publish_session_plan(folder, files):
    """Exclusive fresh directory; publish the session marker only after its inputs.

    On IO failure retain the incomplete directory for diagnosis. Never overwrite
    an existing session or silently retry it. No latest-session pointer is changed.
    Deployment owns the parent directory; this is not an untrusted upload API.
    """
    files = dict(files)
    folder = Path(folder)
    metadata = _verify_artifacts(folder, files)
    try:
        folder.mkdir(mode=0o750)
    except FileExistsError as exc:
        raise RuntimeError('Session already exists; use a NEW name, old maps will not be overwritten') from exc
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in sorted(ARTIFACT_NAMES - {'session.json'}) + ['session.json']:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640, dir_fd=directory)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(files[name])
                stream.flush()
                os.fsync(stream.fileno())
        os.fsync(directory)
    finally:
        os.close(directory)
    return metadata
