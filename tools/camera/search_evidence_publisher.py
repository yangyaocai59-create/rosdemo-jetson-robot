"""Bounded asynchronous transport for exact detector input RGB evidence."""
from collections import Counter
import queue
import threading


class EvidencePublisher:
    """Never block inference on a slow reliable image subscriber.

    Caller controls source rate, checks freshness and preserves the ROS Image
    unchanged. Dropped frames remain observable; consumers must match stamps.
    """
    def __init__(self, publisher, *, queue_depth=2, max_bytes=4 * 1024 * 1024,
                 clock_ns=None, max_age_s=1.0):
        if queue_depth <= 0 or max_bytes <= 0:
            raise ValueError('invalid evidence publisher bounds')
        self.publisher = publisher
        self.max_bytes = max_bytes
        self.clock_ns = clock_ns
        self.max_age_ns = int(max_age_s * 1e9)
        self.queue = queue.Queue(maxsize=queue_depth)
        self.stopping = threading.Event()
        self._lock = threading.Lock()
        self._counts = Counter()
        self._thread = threading.Thread(target=self._run, name='evidence_publish', daemon=True)
        self._thread.start()

    def _count(self, key):
        with self._lock:
            self._counts[key] += 1

    def submit(self, message, has_detection):
        if self.stopping.is_set() or not has_detection or not self.publisher.get_subscription_count():
            return False
        if len(message.data) > self.max_bytes:
            self._count('oversize_dropped')
            return False
        try:
            self.queue.put_nowait(message)
        except queue.Full:
            self._count('queue_full_dropped')
            return False
        self._count('enqueued')
        return True

    def _run(self):
        while not self.stopping.is_set():
            try:
                message = self.queue.get(timeout=.1)
            except queue.Empty:
                continue
            try:
                if not self.publisher.get_subscription_count():
                    self._count('unsubscribed_dropped')
                    continue
                if self.clock_ns is not None:
                    stamp = message.header.stamp.sec * 1_000_000_000 + message.header.stamp.nanosec
                    if not 0 <= self.clock_ns() - stamp <= self.max_age_ns:
                        self._count('stale_dropped')
                        continue
                self.publisher.publish(message)
                self._count('published')
            except Exception:
                self._count('publish_errors')
            finally:
                self.queue.task_done()

    def stats(self):
        with self._lock:
            return dict(self._counts, queued=self.queue.qsize())

    def close(self, timeout_s=1.0):
        self.stopping.set()
        self._thread.join(timeout_s)
        return not self._thread.is_alive()
