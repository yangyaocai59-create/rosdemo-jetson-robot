"""Bind a task to observed SLAM publisher endpoints, without starting ROS.

DDS discovery identity detects observed publisher replacement; it does not
prove process liveness, map contents, TF ownership of every received sample,
or a relocalization/reset inside the same publishers. Existing data-age and
map checks remain mandatory. Graph discovery can lag or temporarily disappear.
"""
from dataclasses import asdict, dataclass
import math
import json
import re
import time
from pathlib import Path
from framework.map_bundle import receipt_digest, MapBundleError


class LocalizationSessionError(RuntimeError):
    pass


@dataclass(frozen=True)
class PublisherSession:
    node: str
    map_gid: str
    tf_gid: str


def parse_start_context(value):
    """Validate a trusted Manager receipt; this is not a motion capability."""
    if isinstance(value, str):
        if len(value) > 4096:
            raise LocalizationSessionError('localization receipt too large')
        try:value = json.loads(value)
        except ValueError as exc:raise LocalizationSessionError('invalid localization receipt JSON') from exc
    keys={'schema_version','task_id','prefix','pgm_sha256','publisher_session','map_bundle_digest'}
    if not isinstance(value, dict) or set(value) != keys or type(value.get('schema_version')) is not int or value['schema_version'] != 2:
        raise LocalizationSessionError('invalid localization receipt schema')
    if not isinstance(value['task_id'], str) or not 1 <= len(value['task_id']) <= 256 or not value['task_id'].strip() or '\x00' in value['task_id']:
        raise LocalizationSessionError('invalid localization receipt task')
    if not isinstance(value['prefix'], str) or len(value['prefix']) > 2048 or not value['prefix'].startswith('/') or '\x00' in value['prefix']:
        raise LocalizationSessionError('invalid localization receipt map path')
    if not isinstance(value['pgm_sha256'], str) or re.fullmatch(r'[0-9a-f]{64}',value['pgm_sha256']) is None:
        raise LocalizationSessionError('invalid localization receipt map digest')
    if not isinstance(value['map_bundle_digest'],str) or re.fullmatch(r'[0-9a-f]{64}',value['map_bundle_digest']) is None:
        raise LocalizationSessionError('invalid localization map bundle digest')
    session=value['publisher_session']
    if (not isinstance(session, dict) or set(session) != {'node','map_gid','tf_gid'} or
            session.get('node') != '/slam_toolbox' or any(
                not isinstance(session.get(k), str) or re.fullmatch(r'[0-9a-f]{48}',session[k]) is None
                or session[k]=='0'*48 for k in ('map_gid','tf_gid'))):
        raise LocalizationSessionError('invalid localization receipt endpoints')
    return dict(value,publisher_session=dict(session))


def make_start_context(check, task_id):
    """Copy the *current task preflight*, never a display cache or payload."""
    if not isinstance(check,dict) or check.get('ready') is not True:
        raise LocalizationSessionError('fresh localization preflight required')
    loaded=check.get('loaded_map')
    if not isinstance(loaded,dict) or loaded.get('mode') != 'localization':
        raise LocalizationSessionError('localization map receipt required')
    session=loaded.get('publisher_session')
    if (not isinstance(session,dict) or session.get('scope')!='observed_dds_publisher_endpoints'
            or session.get('invalidated') is not False or session.get('error') is not None):
        raise LocalizationSessionError('valid localization publisher receipt required')
    bundle=loaded.get('disk_bundle')
    try:
        digest=receipt_digest(bundle)
        if bundle['files']['.pgm']['sha256']!=loaded.get('sha256'):
            raise MapBundleError('inconsistent map bundle receipt')
    except MapBundleError as exc:
        raise LocalizationSessionError(str(exc)) from exc
    return parse_start_context({'schema_version':2,'map_bundle_digest':digest,'task_id':task_id,'prefix':loaded.get('prefix'),
                                'pgm_sha256':loaded.get('sha256'),'publisher_session':session.get('expected')})


def verify_start_context(receipt, *, task_id, prefix, pgm_sha256, session, map_bundle_digest):
    receipt=parse_start_context(receipt)
    if (receipt['task_id']!=task_id or Path(receipt['prefix']).resolve()!=Path(prefix).resolve()
            or receipt['pgm_sha256']!=pgm_sha256 or receipt['map_bundle_digest']!=map_bundle_digest or not isinstance(session,PublisherSession)
            or receipt['publisher_session']!=asdict(session)):
        raise LocalizationSessionError('localization changed since task preflight; new check required')


def _endpoint(info, topic_type):
    if (getattr(info, 'node_name', None) != 'slam_toolbox' or
            getattr(info, 'node_namespace', None) != '/' or
            getattr(info, 'topic_type', None) != topic_type):
        raise LocalizationSessionError('unexpected localization publisher identity/type')
    gid = getattr(info, 'endpoint_gid', None)
    if (not isinstance(gid, (list, tuple, bytes, bytearray)) or len(gid) != 24 or
            any(type(x) is not int or not 0 <= x <= 255 for x in gid) or not any(gid)):
        raise LocalizationSessionError('localization endpoint GID unavailable')
    return bytes(gid).hex()


def read_publisher_session(publishers):
    """Read exactly one /map and one root slam_toolbox /tf publisher.

    Other nodes' /tf publishers (EKF, robot state) are expected. Any additional
    /map publisher is ambiguous. Never select the first matching publisher.
    """
    try:
        maps = list(publishers('/map'))
        if len(maps) != 1:
            raise LocalizationSessionError('expected exactly one map publisher')
        map_gid = _endpoint(maps[0], 'nav_msgs/msg/OccupancyGrid')
        transforms = [p for p in publishers('/tf') if getattr(p, 'node_name', None) == 'slam_toolbox']
        if len(transforms) != 1:
            raise LocalizationSessionError('expected exactly one SLAM TF publisher')
        tf_gid = _endpoint(transforms[0], 'tf2_msgs/msg/TFMessage')
        after = list(publishers('/map'))
        if len(after) != 1 or _endpoint(after[0], 'nav_msgs/msg/OccupancyGrid') != map_gid:
            raise LocalizationSessionError('map publisher changed during session sample')
        return PublisherSession('/slam_toolbox', map_gid, tf_gid)
    except LocalizationSessionError:
        raise
    except Exception as exc:
        raise LocalizationSessionError('localization discovery unavailable') from exc


class LocalizationSessionGuard:
    """Single-task sticky binding; a detected change cannot be auto-adopted."""
    def __init__(self, publishers, *, clock=time.monotonic, interval_s=.5):
        if type(interval_s) not in (int, float) or not math.isfinite(interval_s) or interval_s <= 0:
            raise ValueError('invalid session check interval')
        self._publishers, self._clock, self._interval = publishers, clock, interval_s
        self._expected = None
        self._checked = None
        self._last_call = None
        self._error = None

    def bind(self):
        if self._expected is not None or self._error is not None:
            raise LocalizationSessionError('localization session cannot be rebound')
        try:
            self._expected = read_publisher_session(self._publishers)
            self._checked = self._last_call = self._now()
            return self._expected
        except LocalizationSessionError as exc:
            self._error = str(exc)
            raise

    def _now(self):
        now = self._clock()
        if (type(now) not in (int, float) or not math.isfinite(now) or
                (self._last_call is not None and now < self._last_call)):
            raise LocalizationSessionError('localization guard clock invalid')
        return now

    def check(self, *, force=False):
        try:
            if self._error is not None:
                raise LocalizationSessionError(self._error)
            if self._expected is None:
                raise LocalizationSessionError('localization session not bound')
            now = self._now()
            self._last_call = now
            if not force and now - self._checked < self._interval:
                return
            if read_publisher_session(self._publishers) != self._expected:
                raise LocalizationSessionError('localization publishers replaced; old task context invalid')
            self._checked = self._now()
            self._last_call = self._checked
        except LocalizationSessionError as exc:
            self._error = str(exc)
            raise

    def report(self):
        return {'scope':'observed_dds_publisher_endpoints',
                'expected':asdict(self._expected) if self._expected else None,
                'invalidated':self._error is not None,'error':self._error,
                'last_checked_monotonic_s':self._checked,
                'live_map_contents_verified':False,'in_place_relocalization_detected':False,
                'discovery_is_liveness_proof':False}
