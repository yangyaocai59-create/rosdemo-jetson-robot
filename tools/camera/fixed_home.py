"""Fixed, map-bound doorway home; independent of target/search history."""
import math
from pathlib import Path


def home_pose(config, map_prefix, map_sha256):
    if config.get('frame_id') != 'map':
        raise ValueError('Fixed home must use map frame')
    if (Path(config.get('map_prefix', '')).resolve() != Path(map_prefix).resolve()
            or config.get('map_sha256') != map_sha256):
        raise ValueError('Fixed doorway belongs to another map; explicitly configure its home first')
    pose = config.get('pose')
    if (not isinstance(pose, list) or len(pose) != 3 or
            not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    and math.isfinite(v) for v in pose)):
        raise ValueError('Invalid fixed doorway pose')
    return list(pose)


def require_at_home(current, home):
    if len(current) != 3 or not all(math.isfinite(v) for v in current):
        raise ValueError('Invalid current pose')
    distance = math.hypot(current[0]-home[0], current[1]-home[1])
    yaw_error = abs(math.remainder(current[2]-home[2], 2*math.pi))
    if distance > .15 or yaw_error > .20:
        raise ValueError(
            f'Return pose outside tolerance: distance={distance:.3f} m (limit 0.150 m), '
            f'yaw error={math.degrees(yaw_error):.2f} deg (limit {math.degrees(.20):.2f} deg). '
            'Return verification incomplete; inspect localization and final heading.')


def require_in_doorway(current, center, radius):
    """Departure membership only; heading and task return pose are independent."""
    if isinstance(radius,bool) or not isinstance(radius,(int,float)) or not math.isfinite(radius) or not 0<radius<=1:
        raise ValueError('Doorway radius must be finite and within (0, 1] m')
    if len(current)!=3 or not all(math.isfinite(v) for v in current):
        raise ValueError('Invalid current pose')
    distance=math.hypot(current[0]-center[0],current[1]-center[1])
    if distance>radius:
        raise ValueError(f'Outside doorway region: {distance:.3f} m > {radius:.3f} m. Search refused; return to the doorway separately.')
