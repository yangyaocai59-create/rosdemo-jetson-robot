"""Conservative estimates from synchronized depth, camera intrinsics and TF."""
import math
import cv2
import numpy as np


def camera_point(target, info):
    z = target.get('depth_z_m')
    if isinstance(z, bool) or not isinstance(z, (int, float)) or not math.isfinite(z) or z <= 0:
        raise ValueError('depth_unavailable')
    if info.distortion_model not in ('plumb_bob', 'rational_polynomial'):
        raise ValueError('unsupported_distortion_model')
    k = np.asarray(info.k, dtype=np.float64).reshape(3, 3)
    d = np.asarray(info.d, dtype=np.float64)
    if not np.isfinite(k).all() or not np.isfinite(d).all() or k[0,0] <= 0 or k[1,1] <= 0:
        raise ValueError('invalid_intrinsics')
    box = target.get('box_xyxy', [])
    if len(box) != 4 or not np.isfinite(box).all():
        raise ValueError('invalid_box')
    x0,y0,x1,y1=box
    if not (0 <= x0 < x1 <= info.width and 0 <= y0 < y1 <= info.height):
        raise ValueError('box_outside_image')
    pixel = np.array([[[float((x0+x1)/2), float((y0+y1)/2)]]], dtype=np.float64)
    try:
        xy = cv2.undistortPoints(pixel,k,d if d.size else None).reshape(2)
    except cv2.error as exc:
        raise ValueError('invalid_intrinsics') from exc
    if not np.isfinite(xy).all():
        raise ValueError('invalid_projection')
    return np.array([xy[0]*z, xy[1]*z, z])


def transform_point(point, transform):
    t,q=transform.translation,transform.rotation
    quat=np.array([q.x,q.y,q.z,q.w],dtype=float)
    norm=np.linalg.norm(quat)
    v=np.array([t.x,t.y,t.z],dtype=float)
    if not np.isfinite(quat).all() or norm < 1e-8 or not np.isfinite(v).all():
        raise ValueError('invalid_tf')
    x,y,z,w=quat/norm
    matrix=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                     [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                     [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
    result=matrix@point+v
    if not np.isfinite(result).all(): raise ValueError('invalid_tf')
    return result
