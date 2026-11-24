"""Actual Humble SLAM Toolbox modifying endpoints used by this workspace.

Remapping is cooperative process isolation, not DDS access control. Read-only
map and serialization services are deliberately outside this change boundary.
"""
import re

MODIFYING_ENDPOINTS = {
    'initial_pose': '/initialpose',
    'load_map': '/slam_toolbox/deserialize_map',
    'reset': '/slam_toolbox/clear_localization_buffer',
    'pause_measurements': '/slam_toolbox/pause_new_measurements',
}


def endpoint_plan(private_prefix):
    if (not isinstance(private_prefix, str)
            or re.fullmatch(r'/[A-Za-z_][A-Za-z0-9_]*(/[A-Za-z_][A-Za-z0-9_]*)*', private_prefix) is None
            or private_prefix.endswith('/') or '//' in private_prefix
            or private_prefix in ('/slam_toolbox', '/initialpose')):
        raise ValueError('explicit private ROS namespace required')
    return {kind: {'public': public,
                   'native': private_prefix+'/'+kind}
            for kind, public in MODIFYING_ENDPOINTS.items()}


def native_remappings(private_prefix):
    return [(row['public'], row['native']) for row in endpoint_plan(private_prefix).values()]
