"""Bounded, exact-source-time RGB evidence storage for a single search task."""
from collections import OrderedDict
from dataclasses import dataclass
import threading
import time

from image_validation import image_error


@dataclass(frozen=True)
class EvidenceImage:
    stamp_ns: int
    frame_id: str
    width: int
    height: int
    step: int
    encoding: str
    data: bytes
    motion_state: str


class EvidenceBuffer:
    """Store only bounded RGB frames; pin confirmed stamps across eviction.

    The caller spins ROS while waiting for late images. A pinned frame does not
    expire while the vehicle stops; no new detection is required to retrieve it.
    """
    def __init__(self, capacity=30, max_age_s=3.0, max_bytes=64 * 1024 * 1024):
        if capacity < 2 or max_age_s <= 0 or max_bytes <= 0:
            raise ValueError('invalid image buffer limits')
        self.capacity = capacity
        self.max_age_ns = int(max_age_s * 1e9)
        self.max_bytes = max_bytes
        self._frames = OrderedDict()
        self._pinned = {}
        self._expected = {}
        self._conflicts = set()
        self._ambiguous_stamps = set()
        # Once a frame has left the bounded cache, we can no longer prove
        # whether a later retransmission with that identity conflicts with it.
        # Refuse previously evicted source times for the rest of this task.
        # This bounded high-water mark deliberately favors missing a late
        # image over pairing a detection with an unprovable replacement.
        self._retired_through_ns = 0
        self._pin_deadline = 0.0
        self._lock = threading.Lock()

    def receive(self, msg, now_ns, motion_state='unknown'):
        if type(now_ns) is not int or now_ns <= 0:
            return False
        if image_error(msg, 'rgb8', now_ns, self.max_age_ns / 1e9) is not None:
            return False
        stamp = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
        if len(msg.data) > self.max_bytes:
            return False
        frame = EvidenceImage(stamp, str(msg.header.frame_id), msg.width, msg.height,
                              msg.step, msg.encoding, bytes(msg.data), str(motion_state))
        with self._lock:
            key = (stamp, frame.frame_id, frame.width, frame.height)
            previous = self._frames.get(key)
            pinned = self._pinned.get(stamp)
            if stamp <= self._retired_through_ns and previous is None and pinned is None:
                return False
            if previous is None and pinned is not None and (pinned.stamp_ns, pinned.frame_id, pinned.width, pinned.height) == key:
                previous = pinned
            if (stamp in self._pinned and self._expected[stamp] is None and pinned is not None and
                    (pinned.stamp_ns, pinned.frame_id, pinned.width, pinned.height) != key):
                self._ambiguous_stamps.add(stamp)
                self._pinned[stamp] = None
            # The same source identity and timestamp must not name two RGB
            # images. Once ambiguous, that key cannot serve as evidence.
            if previous is not None and (previous.step != frame.step or previous.data != frame.data):
                self._conflicts.add(key)
                if stamp in self._pinned and self._expected[stamp] is None:
                    self._ambiguous_stamps.add(stamp)
                if stamp in self._pinned and self._pinned[stamp] is not None:
                    pinned = self._pinned[stamp]
                    if (pinned.stamp_ns, pinned.frame_id, pinned.width, pinned.height) == key:
                        self._pinned[stamp] = None
            # A callback racing after confirmation may supply an exact stamp.
            if (stamp in self._pinned and self._pinned[stamp] is None and
                    time.monotonic() <= self._pin_deadline and key not in self._conflicts and
                    stamp not in self._ambiguous_stamps and
                    self._matches(frame, self._expected[stamp])):
                self._pinned[stamp] = frame
            self._frames[key] = frame
            self._frames.move_to_end(key)
            cutoff = now_ns - self.max_age_ns
            for key in list(self._frames):
                if key[0] < cutoff:
                    del self._frames[key]
                    self._retired_through_ns = max(self._retired_through_ns, key[0])
            while len(self._frames) > self.capacity or sum(len(v.data) for v in self._frames.values()) > self.max_bytes:
                evicted_key, _ = self._frames.popitem(last=False)
                self._retired_through_ns = max(self._retired_through_ns, evicted_key[0])
            # Retain at most the two explicitly expected pinned identities
            # beyond cache eviction. Legacy ambiguity is recorded by stamp,
            # so arbitrary source identities cannot grow this set unboundedly.
            pinned_keys = set()
            for stamp, meta in self._expected.items():
                if meta is not None and isinstance(meta.get('frame_id'), str) and type(meta.get('image_width')) is int and type(meta.get('image_height')) is int:
                    pinned_keys.add((stamp, meta['frame_id'], meta['image_width'], meta['image_height']))
            self._conflicts.intersection_update(set(self._frames) | pinned_keys)
        return True

    @staticmethod
    def _matches(frame, expected):
        if expected is None:
            return True  # legacy callers only; production supplies metadata
        return (isinstance(expected.get('frame_id'), str) and bool(expected['frame_id'].strip()) and
                type(expected.get('image_width')) is int and type(expected.get('image_height')) is int and
                expected['frame_id'] == frame.frame_id and expected['image_width'] == frame.width and
                expected['image_height'] == frame.height)

    def pin(self, stamps, expected=None):
        stamps = tuple(stamps)
        if len(stamps) != 2 or len(set(stamps)) != 2 or any(type(s) is not int or s <= 0 for s in stamps):
            raise ValueError('exactly two distinct positive image stamps required')
        if expected is not None and (not isinstance(expected, dict) or any(
                not isinstance(expected.get(s), dict) for s in stamps)):
            raise ValueError('expected metadata required for each stamp')
        with self._lock:
            self._ambiguous_stamps.clear()
            self._expected = {s: None if expected is None else dict(expected[s]) for s in stamps}
            self._pinned = {}
            for stamp in stamps:
                candidates = [frame for key, frame in self._frames.items()
                              if key[0] == stamp and key not in self._conflicts and
                              self._matches(frame, self._expected[stamp])]
                # Legacy callers may not choose arbitrarily across sources.
                self._pinned[stamp] = candidates[0] if len(candidates) == 1 else None
                if self._expected[stamp] is None and len(candidates) > 1:
                    self._ambiguous_stamps.add(stamp)
            self._pin_deadline = time.monotonic() + self.max_age_ns / 1e9

    def get_pinned(self, stamps):
        with self._lock:
            return next((self._pinned[s] for s in stamps if self._pinned.get(s) is not None), None)

    def has_recent_frame(self, now_ns, max_age_s=1.0):
        """Whether this subscriber has actually received a fresh RGB frame.

        A detector message alone cannot establish that its separate RGB
        subscription was discovered or received the matching frame.
        """
        if type(now_ns) is not int or now_ns <= 0 or max_age_s <= 0:
            return False
        age_ns = int(max_age_s * 1e9)
        with self._lock:
            return any(0 <= now_ns - key[0] <= age_ns for key in self._frames)

    def pin_status(self):
        """Snapshot exact-stamp availability without exposing image data."""
        with self._lock:
            return {stamp: frame is not None for stamp, frame in self._pinned.items()}

    def release(self):
        with self._lock:
            self._pinned.clear()
            self._expected.clear()
            self._ambiguous_stamps.clear()
            self._conflicts.intersection_update(self._frames)
            self._pin_deadline = 0.0
