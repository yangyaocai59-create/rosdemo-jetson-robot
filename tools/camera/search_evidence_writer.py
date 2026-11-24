"""Atomically save the exact RGB frame that triggered task confirmation."""
from dataclasses import asdict, is_dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
import uuid

import cv2
import numpy as np
try:
    from .two_frame_confirmation import _envelope_valid
except ImportError:  # Also run as a standalone worker script.
    from two_frame_confirmation import _envelope_valid


def _fields(confirmation):
    if is_dataclass(confirmation):
        return asdict(confirmation)
    if isinstance(confirmation, dict):
        return dict(confirmation)
    raise ValueError('invalid confirmation evidence')


def _json_finite(value):
    """Preserve missing/bad sensor values as JSON null, never NaN/Infinity."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_finite(item) for item in value]
    return value


def save_evidence(output_root, confirmation, frame, *, map_target_position=None,
                  position_unavailable_reason='not_computed_for_visual_evidence'):
    """Return saved metadata; raise on missing/mismatched image or write error.

    No depth or map transform is required, and neither is guessed. The RGB
    image is tied to the corresponding already-confirmed detector source stamp.
    """
    if frame is None:
        raise ValueError('EVIDENCE_IMAGE_MISSING')
    confirmation = _fields(confirmation)
    first, second, confirmed_at = (confirmation.get(name) for name in
                                    ('first_stamp_ns', 'second_stamp_ns', 'confirmed_at_ns'))
    if (any(type(stamp) is not int for stamp in (first, second, confirmed_at)) or
            not 0 < first < second <= confirmed_at):
        raise ValueError('two-frame confirmation timestamp mismatch')
    target_class = confirmation.get('target_class')
    if not isinstance(target_class, str) or not target_class:
        raise ValueError('two-frame confirmation target mismatch')
    frames = (confirmation.get('first_frame'), confirmation.get('second_frame'))
    detections = (confirmation.get('first_detection'), confirmation.get('second_detection'))
    identities = []
    for stamp, source, selected_object in zip((first, second), frames, detections):
        if (not _envelope_valid(source) or source['stamp_ns'] != stamp or
                not isinstance(selected_object, dict) or selected_object.get('label') != target_class or
                _json_finite(selected_object) not in [_json_finite(obj) for obj in source['objects']]):
            raise ValueError('two-frame confirmation detection mismatch')
        identities.append((source.get('frame_id'), source.get('detector_instance_id'),
                           source.get('image_width', 640), source.get('image_height', 480)))
    if identities[0] != identities[1]:
        raise ValueError('two-frame confirmation source mismatch')
    if frame.stamp_ns == confirmation.get('second_stamp_ns'):
        selected, detection = confirmation.get('second_detection'), confirmation.get('second_frame')
    elif frame.stamp_ns == confirmation.get('first_stamp_ns'):
        selected, detection = confirmation.get('first_detection'), confirmation.get('first_frame')
    else:
        raise ValueError('evidence image stamp does not match confirmed frame')
    if (not isinstance(target_class, str) or not target_class or
            not isinstance(confirmation.get('task_id'), str) or not confirmation['task_id'] or
            not isinstance(selected, dict) or selected.get('label') != target_class or
            not isinstance(detection, dict) or detection.get('stamp_ns') != frame.stamp_ns or
            not isinstance(detection.get('objects'), list) or
            _json_finite(selected) not in [_json_finite(obj) for obj in detection['objects']]):
        raise ValueError('confirmed detection and evidence image mismatch')
    if (detection.get('image_width', frame.width) != frame.width or
            detection.get('image_height', frame.height) != frame.height or
            detection.get('frame_id', frame.frame_id) != frame.frame_id):
        raise ValueError('image dimensions or frame id do not match detection')
    box = selected.get('box_xyxy')
    if (not isinstance(box, (list, tuple)) or len(box) != 4 or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in box)):
        raise ValueError('invalid detection box')
    x1, y1, x2, y2 = box
    if x1 >= x2 or y1 >= y2 or x2 <= 0 or y2 <= 0 or x1 >= frame.width or y1 >= frame.height:
        raise ValueError('detection box does not intersect image')
    if frame.encoding != 'rgb8' or frame.step < frame.width * 3 or len(frame.data) != frame.height * frame.step:
        raise ValueError('invalid RGB evidence image')
    rgb = np.frombuffer(frame.data, np.uint8).reshape(frame.height, frame.step)[:, :frame.width * 3].reshape(frame.height, frame.width, 3)
    color = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    marked = color.copy()
    p1 = (max(0, min(frame.width-1, int(x1))), max(0, min(frame.height-1, int(y1))))
    p2 = (max(0, min(frame.width-1, int(x2))), max(0, min(frame.height-1, int(y2))))
    cv2.rectangle(marked, p1, p2, (0, 255, 0), 2)
    cv2.putText(marked, str(target_class), (p1[0], max(12, p1[1]-5)), cv2.FONT_HERSHEY_SIMPLEX, .45, (0,255,0), 1)
    z = selected.get('depth_z_m')
    depth_available = isinstance(z, (int, float)) and not isinstance(z, bool) and math.isfinite(z) and z > 0
    if map_target_position is not None and (
            not depth_available or not isinstance(map_target_position, dict)
            or map_target_position.get('frame_id') != 'map'
            or any(isinstance(map_target_position.get(key), bool)
                   or not isinstance(map_target_position.get(key), (int, float))
                   or not math.isfinite(map_target_position[key])
                   for key in ('x_m', 'y_m', 'z_m'))):
        # Coordinate estimation is optional: reject only the coordinate, not
        # the verified photo, even when the caller supplies invalid values.
        map_target_position = None
        position_unavailable_reason = 'invalid_optional_map_position_or_source_depth'
    if map_target_position is not None:
        position_status = 'estimated'
        position_reason = None
        map_target_position = _json_finite(map_target_position)
    else:
        position_status = 'unavailable'
        position_reason = str(position_unavailable_reason or 'not_computed_for_visual_evidence')
    root = Path(output_root).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix='.evidence-', dir=root))
    final = root / ('evidence_' + str(frame.stamp_ns) + '_' + uuid.uuid4().hex[:12])
    try:
        files = {}
        for name, image in (('color.jpg', color), ('detected.jpg', marked)):
            path = temp / name
            if not cv2.imwrite(str(path), image) or not path.is_file() or path.stat().st_size <= 0:
                raise RuntimeError('image write failed: ' + name)
            files[name] = {'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        metadata = {
            'schema_version': 1, 'task_id': confirmation['task_id'], 'target': _json_finite(selected),
            'confirmation_rule': 'two_distinct_frames', 'confirmation_frame_count': 2,
            'first_stamp_ns': confirmation['first_stamp_ns'], 'second_stamp_ns': confirmation['second_stamp_ns'],
            'confirmed_at_ns': confirmation['confirmed_at_ns'], 'source_stamp_ns': frame.stamp_ns,
            'frame_id': frame.frame_id, 'image_width': frame.width, 'image_height': frame.height,
            'motion_state_at_capture': frame.motion_state, 'detections': _json_finite(detection),
            'depth_available': bool(depth_available), 'depth_z_m': float(z) if depth_available else None,
            'position_status': position_status, 'map_target_position': map_target_position,
            'position_unavailable_reason': position_reason, 'files': files,
        }
        metadata_path = temp / 'metadata.json'
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        if metadata_path.stat().st_size <= 0:
            raise RuntimeError('metadata write failed')
        os.rename(temp, final)
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return {'saved': str(final), 'source_stamp_ns': frame.stamp_ns,
            'target': _json_finite(selected), 'depth_available': bool(depth_available),
            'position_status': position_status, 'map_target_position': map_target_position,
            'position_unavailable_reason': position_reason}
