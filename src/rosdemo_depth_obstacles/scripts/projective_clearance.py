"""Conservative, read-only free-space proof for a historical 3-D voxel.

This is an experimental diagnostic, not a costmap clearing plugin. A missing
pixel, occlusion, out-of-view corner or unsupported projection prevents proof.
"""
from itertools import product
import numpy as np


def decode_depth(msg):
    if msg.encoding not in ('16UC1', '32FC1'):
        raise ValueError('unsupported_depth_encoding')
    dtype = np.dtype(('>' if msg.is_bigendian else '<') +
                     ('u2' if msg.encoding == '16UC1' else 'f4'))
    if msg.width <= 0 or msg.height <= 0 or msg.step < msg.width*dtype.itemsize:
        raise ValueError('invalid_depth_layout')
    if len(msg.data) != msg.height*msg.step:
        raise ValueError('invalid_depth_size')
    depth = np.ndarray((msg.height, msg.width), dtype=dtype,
                       buffer=bytes(msg.data), strides=(msg.step, dtype.itemsize))
    return depth.astype(np.float32) * (.001 if msg.encoding == '16UC1' else 1.)


def prove_free(depth, projection, low, high, rotation, translation,
               margin=.05, min_depth=.30, max_depth=6.):
    """Project all corners; require every pixel in expanded bounding rectangle.

    rotation/translation transform the candidate's frame into the rectified
    optical frame. Bounding rectangle over-approximates the box silhouette.
    Valid background must lie beyond its farthest corner plus margin. This
    proves only measured free space under the supplied calibration assumptions.
    """
    p = np.asarray(projection, dtype=float).reshape(3, 4)
    if (not np.isfinite(p).all() or p[0, 0] <= 0 or p[1, 1] <= 0
            or not np.allclose(p[:, 3], 0)
            or not np.allclose(p[2], [0, 0, 1, 0])):
        return {'state': 'unsupported_projection'}
    low, high = np.asarray(low), np.asarray(high)
    if not np.isfinite([low, high]).all() or np.any(high <= low):
        return {'state': 'invalid_box'}
    corners = np.array(list(product(*zip(low, high)))) @ np.asarray(rotation).T + translation
    if not np.isfinite(corners).all() or np.min(corners[:, 2]) <= 0:
        return {'state': 'behind_camera'}
    projected = corners @ p[:, :3].T
    uv = projected[:, :2] / projected[:, 2:3]
    x0, y0 = np.floor(uv.min(axis=0)).astype(int)-1
    x1, y1 = np.ceil(uv.max(axis=0)).astype(int)+1
    if x0 < 0 or y0 < 0 or x1 >= depth.shape[1] or y1 >= depth.shape[0]:
        return {'state': 'outside_view'}
    patch = depth[y0:y1+1, x0:x1+1]
    valid = np.isfinite(patch) & (patch >= min_depth) & (patch <= max_depth)
    result = dict(pixels=int(patch.size), valid_pixels=int(valid.sum()),
                  box_far_depth=float(corners[:, 2].max()),
                  pixel_box=[int(x0), int(y0), int(x1), int(y1)])
    if not valid.all():
        return dict(result, state='unobserved')
    minimum = float(patch.min())
    return dict(result, nearest_depth=minimum,
                state='free' if minimum > corners[:, 2].max()+margin else 'occupied_or_occluded')
