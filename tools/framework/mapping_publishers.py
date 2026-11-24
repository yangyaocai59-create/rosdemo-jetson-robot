"""Bounded publisher set for native async mapping, not TF source authentication.

SLAM Toolbox 2.6.10 creates a map-transform broadcaster and an interactive
visualization broadcaster on the same node, even when interactive mode is off.
Bind both discovered GIDs; do not choose an arbitrary 'first' TF endpoint.
Legacy one-GID records remain readable, never silently broadened in place.
"""
from framework.localization_session import LocalizationSessionError, _endpoint


def endpoint_ids(value):
    if not isinstance(value, dict) or value.get('node') != '/slam_toolbox':
        raise ValueError('mapping publisher identity required')
    if set(value) == {'node', 'map_gid', 'tf_gid'}:
        transforms = [value['tf_gid']]
    elif set(value) == {'node', 'map_gid', 'tf_gids'}:
        transforms = value['tf_gids']
        if (not isinstance(transforms, list) or not 1 <= len(transforms) <= 2
                or any(not isinstance(gid, str) for gid in transforms)
                or transforms != sorted(set(transforms))):
            raise ValueError('canonical bounded mapping TF publisher set required')
    else:
        raise ValueError('unsupported mapping publisher fields')
    import re
    ids = [value['map_gid'], *transforms]
    if (any(not isinstance(gid, str) or re.fullmatch('[0-9a-f]{48}', gid) is None
            or gid == '0' * 48 for gid in ids) or len(set(ids)) != len(ids)):
        raise ValueError('distinct nonzero mapping publisher GIDs required')
    return frozenset(ids)


def read_mapping_session(publishers):
    def sample():
        maps = list(publishers('/map'))
        if len(maps) != 1:
            raise LocalizationSessionError('expected exactly one mapping publisher')
        transforms = [p for p in publishers('/tf') if getattr(p, 'node_name', None) == 'slam_toolbox']
        value = dict(node='/slam_toolbox', map_gid=_endpoint(maps[0], 'nav_msgs/msg/OccupancyGrid'),
                     tf_gids=sorted(_endpoint(p, 'tf2_msgs/msg/TFMessage') for p in transforms))
        endpoint_ids(value)
        return value
    try:
        before = sample()
        if sample() != before:
            raise LocalizationSessionError('mapping publisher set changed during sample')
        return before
    except LocalizationSessionError:
        raise
    except Exception as exc:
        raise LocalizationSessionError('mapping publisher set unavailable: ' + str(exc)[:180]) from exc
