"""Confirm a requested class in two distinct, fresh camera source frames.

This module has no ROS or robot-control dependencies. Timestamps passed here must
all use the same clock as the image source, in integer nanoseconds.
"""
from copy import deepcopy
from dataclasses import dataclass
import math
import time

def _envelope_valid(message):
    """Check transport and image metadata without depending on optional depth."""
    if not isinstance(message, dict) or message.get('status') != 'ok':
        return False
    if type(message.get('stamp_ns')) is not int or message['stamp_ns'] <= 0:
        return False
    if any(type(message.get(key, default)) is not int or not 8 <= message.get(key, default) <= 4096
           for key, default in (('image_width', 640), ('image_height', 480))):
        return False
    # Old producers may omit these fields. If present, accept only useful,
    # bounded identifiers so malformed metadata cannot silently bridge streams.
    for key in ('frame_id', 'detector_instance_id'):
        if key in message and (not isinstance(message[key], str) or
                               not message[key].strip() or len(message[key]) > 256):
            return False
    objects = message.get('objects')
    return isinstance(objects, list) and all(isinstance(obj, dict) and isinstance(obj.get('label'), str)
                                             for obj in objects)


@dataclass(frozen=True)
class ConfirmationEvidence:
    task_id: str
    target_class: str
    first_stamp_ns: int
    second_stamp_ns: int
    confirmed_at_ns: int
    first_detection: dict
    second_detection: dict
    first_frame: dict
    second_frame: dict


class TwoFrameConfirmer:
    """Recognize a class twice without requiring centering, depth or tracking.

    Healthy empty frames do not erase a candidate. Malformed/failed detector
    messages do: a stream interruption must not bridge two image sequences.
    An event is emitted at most once per reset.
    """
    def __init__(self, target_class, *, min_confidence=0.35,
                 confirmation_window_s=1.0, max_frame_age_s=1.0, clock_ns=time.monotonic_ns):
        if not isinstance(target_class, str) or not target_class:
            raise ValueError('target_class must be a nonempty string')
        for name, value in (('min_confidence', min_confidence),
                            ('confirmation_window_s', confirmation_window_s),
                            ('max_frame_age_s', max_frame_age_s)):
            if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
                raise ValueError(f'{name} must be finite')
        if not 0 <= min_confidence <= 1 or confirmation_window_s <= 0 or max_frame_age_s <= 0:
            raise ValueError('invalid confirmation policy')
        self.target_class = target_class
        self.min_confidence = float(min_confidence)
        self.window_ns = int(confirmation_window_s * 1_000_000_000)
        self.max_age_ns = int(max_frame_age_s * 1_000_000_000)
        if not callable(clock_ns):
            raise ValueError('clock_ns must be callable')
        self._clock_ns = clock_ns
        if not self.window_ns or not self.max_age_ns:
            raise ValueError('confirmation times must be at least one nanosecond')
        self.task_id = None
        self.task_start_ns = None
        self._first = None
        self._last_stamp_ns = 0
        self._source_identity = None
        self._confirmed = False
        self._last_now_ns = None
        self._last_received_ns = None
        self._clock_invalid = False
        self.last_reason = 'NOT_STARTED'

    def reset(self, task_id, task_start_ns):
        if not isinstance(task_id, str) or not task_id:
            raise ValueError('task_id must be a nonempty string')
        if type(task_start_ns) is not int or task_start_ns <= 0:
            raise ValueError('task_start_ns must be a positive integer')
        self.task_id = task_id
        self.task_start_ns = task_start_ns
        self._first = None
        self._last_stamp_ns = 0
        self._source_identity = None
        self._confirmed = False
        self._last_now_ns = None
        self._last_received_ns = None
        self._clock_invalid = False
        self.last_reason = None

    @property
    def candidate_count(self):
        return 2 if self._confirmed else int(self._first is not None)

    def clear_pending(self, reason='STREAM_INVALID'):
        """Forget unconfirmed evidence on explicit stream loss, not an empty frame."""
        if not self._confirmed:
            self._first = None
        self.last_reason = reason

    def _object(self, message):
        width = message.get('image_width', 640)
        height = message.get('image_height', 480)
        found_class = False
        invalid_box = False
        for obj in message['objects']:
            if obj.get('label') != self.target_class:
                continue
            found_class = True
            confidence = obj.get('confidence')
            if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
                    or not math.isfinite(confidence) or not self.min_confidence <= confidence <= 1):
                continue
            box = obj.get('box_xyxy')
            if (not isinstance(box, (list, tuple)) or len(box) != 4
                    or any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in box)):
                invalid_box = True
                continue
            x1, y1, x2, y2 = box
            if x1 >= x2 or y1 >= y2 or x2 <= 0 or y2 <= 0 or x1 >= width or y1 >= height:
                invalid_box = True
                continue
            return obj, None
        if invalid_box:
            return None, 'INVALID_BOX'
        return None, 'NO_QUALIFYING_DETECTION' if found_class else 'WRONG_TARGET_CLASS'

    def qualifying_detection(self, message):
        """Check a single frame's class/box/score; does not confirm or update state."""
        if not _envelope_valid(message):
            return None
        return self._object(message)[0]

    def update(self, message, now_ns):
        if self.task_id is None:
            raise RuntimeError('reset must be called before update')
        if type(now_ns) is not int or now_ns <= 0:
            raise ValueError('now_ns must be a positive integer')
        if self._confirmed:
            self.last_reason = 'ALREADY_CONFIRMED'
            return None
        received_ns = self._clock_ns()
        if type(received_ns) is not int or received_ns < 0:
            raise ValueError('monotonic clock must return a nonnegative integer')
        if (self._clock_invalid or
                (self._last_now_ns is not None and now_ns < self._last_now_ns) or
                (self._last_received_ns is not None and received_ns < self._last_received_ns)):
            # A clock epoch change cannot be repaired by a later frame. The
            # task coordinator must reset after re-establishing its time base.
            self._clock_invalid = True
            self.clear_pending('CLOCK_REGRESSED')
            return None
        self._last_now_ns = now_ns
        self._last_received_ns = received_ns
        if not _envelope_valid(message):
            self.clear_pending()
            return None
        stamp = message['stamp_ns']
        if stamp < self.task_start_ns or stamp > now_ns or now_ns - stamp > self.max_age_ns:
            self.last_reason = 'FRAME_STALE'
            if self._first is not None and now_ns - self._first[0] > min(self.window_ns, self.max_age_ns):
                self._first = None
            return None
        if stamp <= self._last_stamp_ns:
            self.last_reason = 'DUPLICATE_FRAME' if stamp == self._last_stamp_ns else 'OUT_OF_ORDER_FRAME'
            return None
        self._last_stamp_ns = stamp
        # A frame from a different optical frame, detector process or image
        # geometry starts a new evidence sequence, even if its source time is
        # fresh. Absence is an identity of its own: legacy messages can work
        # together, but cannot complete a candidate from a new-format producer.
        # The detector process ID is *not* a camera hardware-session ID.
        source_identity = (message.get('frame_id'), message.get('detector_instance_id'),
                           message.get('image_width', 640), message.get('image_height', 480))
        source_changed = self._source_identity is not None and source_identity != self._source_identity
        if source_changed:
            self._first = None
        self._source_identity = source_identity
        expired = self._first is not None and (
            stamp - self._first[0] > self.window_ns or now_ns - self._first[0] > self.max_age_ns or
            received_ns - self._first[3] > min(self.window_ns, self.max_age_ns))
        if expired:
            self._first = None
        obj, reason = self._object(message)
        if obj is None:
            self.last_reason = 'WINDOW_EXPIRED' if expired else reason
            return None
        snapshot = deepcopy(message)
        selected = deepcopy(obj)
        if self._first is None:
            self._first = (stamp, selected, snapshot, received_ns, now_ns)
            self.last_reason = 'SOURCE_CHANGED' if source_changed else ('WINDOW_EXPIRED' if expired else 'TARGET_FIRST_FRAME')
            return None
        first_stamp, first_obj, first_frame, _, first_now_ns = self._first
        if now_ns <= first_now_ns:
            # Two delayed source frames under a frozen ROS /clock cannot
            # establish that observation is currently live.
            self._first = None
            self.last_reason = 'SOURCE_CLOCK_NOT_ADVANCING'
            return None
        self._confirmed = True
        self.last_reason = 'TARGET_TWO_FRAMES_CONFIRMED'
        return ConfirmationEvidence(
            task_id=self.task_id, target_class=self.target_class,
            first_stamp_ns=first_stamp, second_stamp_ns=stamp, confirmed_at_ns=now_ns,
            first_detection=first_obj, second_detection=selected,
            first_frame=first_frame, second_frame=snapshot)
