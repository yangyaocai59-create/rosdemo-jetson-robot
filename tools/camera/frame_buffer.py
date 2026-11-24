"""Bounded exact-stamp RGB-D handoff between reception and inference."""
import threading
import time


class FrameBuffer:
    def __init__(self, capacity=6, max_bytes=32 * 1024 * 1024):
        if (type(capacity) is not int or capacity < 1 or
                type(max_bytes) is not int or max_bytes < 1):
            raise ValueError('invalid frame buffer limits')
        self.capacity = capacity
        self.max_bytes = max_bytes
        self.frames = {}
        self.last_stamp = 0
        # Keep the selected frame available during inference, even if newer
        # frames evict it from the bounded reception cache.
        self._active = None
        self.condition = threading.Condition()

    @staticmethod
    def _message_bytes(message):
        # Real ROS Images own a byte array. Test stand-ins without data have
        # no image payload; count only color/depth, never conflict flags.
        data = getattr(message, 'data', None)
        return len(data) if data is not None else 0

    def _retained_bytes(self):
        # The active frame may already have been evicted from the cache while
        # inference still holds it. Count that extra live frame exactly once.
        unique = {id(frame): frame for frame in self.frames.values()}
        if self._active is not None:
            unique[id(self._active)] = self._active
        return sum(self._message_bytes(frame[key]) for frame in unique.values()
                   for key in ('color', 'depth') if key in frame)

    def receive(self, stamp, key, message):
        with self.condition:
            if stamp < self.last_stamp or stamp <= 0:
                return False
            frame = (self._active if stamp == self.last_stamp and self._active is not None
                     else self.frames.setdefault(stamp, {}))
            if key in frame:
                # Comparison occurs only for repeated stamps, not for each
                # normal image. Never silently replace a different source.
                try:
                    same = bool(frame[key] == message)
                except Exception:
                    same = False
                if not same:
                    frame['_conflict_' + key] = True
                    self.condition.notify_all()
                    return False
            else:
                incoming_bytes = self._message_bytes(message)
                # Preserve the current inference input: dropping a different
                # queued frame is safe, but mutating the active frame is not.
                for old in sorted(self.frames):
                    if self._retained_bytes() + incoming_bytes <= self.max_bytes:
                        break
                    if self.frames[old] is not frame:
                        del self.frames[old]
                if self._retained_bytes() + incoming_bytes > self.max_bytes:
                    if not frame and self.frames.get(stamp) is frame:
                        del self.frames[stamp]
                    return False
                frame[key] = message
            while len(self.frames) > self.capacity:
                del self.frames[min(self.frames)]
            self.condition.notify_all()
            return True

    def take_latest(self, wait_s=0.025):
        """Wait at most 25 ms for exact depth; missing depth never blocks RGB."""
        deadline = time.monotonic() + wait_s
        with self.condition:
            while True:
                eligible = [s for s, v in self.frames.items()
                            if s > self.last_stamp and 'color' in v and not v.get('_conflict_color')]
                if not eligible:
                    return None
                stamp = max(eligible)
                frame = self.frames[stamp]
                remaining = deadline - time.monotonic()
                if 'depth' in frame or remaining <= 0:
                    self.last_stamp = stamp
                    self._active = frame
                    for old in list(self.frames):
                        if old < stamp:
                            del self.frames[old]
                    result = {'color': frame['color']}
                    if 'depth' in frame and not frame.get('_conflict_depth'):
                        result['depth'] = frame['depth']
                    return stamp, result
                self.condition.wait(remaining)

    def depth_for(self, stamp):
        """Also accept exact depth received during inference, never adjacent frames."""
        with self.condition:
            frame = self._active if stamp == self.last_stamp else self.frames.get(stamp)
            if not frame or frame.get('_conflict_depth'):
                return None
            return frame.get('depth')

    def color_is_unambiguous(self, stamp):
        """Recheck the selected RGB frame after asynchronous inference."""
        with self.condition:
            return (stamp == self.last_stamp and self._active is not None and
                    not self._active.get('_conflict_color'))
