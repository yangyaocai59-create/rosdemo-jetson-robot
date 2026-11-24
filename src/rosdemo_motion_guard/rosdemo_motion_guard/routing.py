"""Explicit opt-in final route. Pure launch planning, no ROS or filesystem IO."""
from pathlib import PurePosixPath
import re

GUARDED_SOURCE_TOPIC = '/navigation/cmd_vel_scan_guarded'


def navigation_source_route(*, enable_motion):
    """Per-session Nav2 producer only; final output has a separate owner.

    No authority credentials, output override or real-motion option. Keeping
    this launch disconnected does not authorize another process to forward it.
    """
    if enable_motion is not False:
        raise ValueError('navigation source cannot own real motion output')
    return dict(scan_output=GUARDED_SOURCE_TOPIC, final_output=None,
                final_output_owned=False, motion_authorized=False)


def lease_route(*,enable_motion,socket_path,authority_generation,boot_id):
    if type(enable_motion) is not bool:raise ValueError('explicit motion mode required')
    for value in (authority_generation,boot_id):
        if not isinstance(value,str) or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',value) is None:
            raise ValueError('explicit authority and boot identities required')
    if (not isinstance(socket_path,str) or not socket_path.startswith('/') or len(socket_path.encode())>107
            or '..' in PurePosixPath(socket_path).parts or str(PurePosixPath(socket_path))!=socket_path
            or PurePosixPath(socket_path).name!='authority.sock'):
        raise ValueError('explicit private authority socket required')
    return dict(scan_output=GUARDED_SOURCE_TOPIC,
        final_output='/cmd_vel' if enable_motion else '/test/foundation/cmd_vel',
        executable='lease_guard_controlled' if enable_motion else 'lease_guard_preview',
        node_name='foundation_lease_guard' if enable_motion else 'foundation_lease_guard_preview',
        socket_path=socket_path,authority_generation=authority_generation,boot_id=boot_id)
