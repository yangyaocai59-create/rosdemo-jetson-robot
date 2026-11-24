"""One bounded JPEG shared by all clients, with stale-frame invalidation."""
import threading
import time


class PreviewCache:
    def __init__(self, interval_s=.2, clock=time.monotonic):
        self.interval_s = interval_s
        self.clock = clock
        self.lock = threading.Lock()
        self.key = None
        self.jpeg = None
        self.last_encode = float('-inf')
        self.encodes = 0

    def get(self, key, render):
        with self.lock:
            now = self.clock()
            if key != self.key and now-self.last_encode >= self.interval_s:
                jpeg = render()
                self.key, self.jpeg = key, jpeg
                self.last_encode = now
                self.encodes += 1
            return self.jpeg


def frame_key(frames, now, max_age_s=2.0):
    # Once a frame expires, its key changes even without another camera callback.
    return tuple((key, value[0] if value and now-value[0] <= max_age_s else None)
                 for key in ('color', 'depth') for value in [frames.get(key)])
