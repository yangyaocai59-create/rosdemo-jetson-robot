from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from search_evidence_publisher import EvidencePublisher
from test_search_evidence import image


class Publisher:
    def __init__(self):
        self.subscribers = 1
        self.received = []
        self.started = threading.Event()
        self.unblock = threading.Event()
        self.unblock.set()
    def get_subscription_count(self):
        return self.subscribers
    def publish(self, message):
        self.started.set()
        self.unblock.wait()
        self.received.append(message)


def test_requires_detection_and_subscriber_preserves_exact_message():
    p = Publisher()
    transport = EvidencePublisher(p)
    stamp = 10_000_000_000
    m = image(stamp)
    try:
        p.subscribers = 0
        assert not transport.submit(m, True)
        p.subscribers = 1
        assert not transport.submit(m, False)
        assert transport.submit(m, True)
        assert p.started.wait(1)
        assert transport.close()
        assert p.received == [m]
        assert transport.stats()['published'] == 1
    finally:
        transport.close()


def test_slow_subscriber_cannot_block_inference_and_queue_is_bounded():
    p = Publisher()
    p.unblock.clear()
    transport = EvidencePublisher(p, queue_depth=2)
    m = image(10_000_000_000)
    try:
        assert transport.submit(m, True)
        assert p.started.wait(1)
        assert transport.submit(m, True)
        assert transport.submit(m, True)
        started = time.monotonic()
        assert not transport.submit(m, True)
        assert time.monotonic() - started < .1
        assert transport.stats()['queue_full_dropped'] == 1
        assert not transport.close(timeout_s=.01)
    finally:
        p.unblock.set()
        assert transport.close()


def test_stale_queued_frames_are_dropped():
    p = Publisher()
    p.unblock.clear()
    now = [10_000_000_000]
    transport = EvidencePublisher(p, clock_ns=lambda: now[0])
    m = image(now[0])
    try:
        assert transport.submit(m, True)
        assert p.started.wait(1)
        assert transport.submit(m, True)
        now[0] += 2_000_000_000
        p.unblock.set()
        deadline = time.monotonic() + 1
        while transport.stats().get('stale_dropped', 0) == 0 and time.monotonic() < deadline:
            time.sleep(.01)
        assert transport.stats()['stale_dropped'] == 1
    finally:
        p.unblock.set()
        assert transport.close()


def test_queued_frame_discarded_when_subscriber_disconnects():
    p = Publisher()
    p.unblock.clear()
    transport = EvidencePublisher(p)
    m = image(10_000_000_000)
    try:
        assert transport.submit(m, True)
        assert p.started.wait(1)
        assert transport.submit(m, True)
        p.subscribers = 0
        p.unblock.set()
        deadline = time.monotonic() + 1
        while transport.stats().get('unsubscribed_dropped', 0) == 0 and time.monotonic() < deadline:
            time.sleep(.01)
        assert transport.stats()['unsubscribed_dropped'] == 1
    finally:
        p.unblock.set()
        assert transport.close()


def test_oversize_frames_are_rejected():
    p = Publisher()
    transport = EvidencePublisher(p, max_bytes=10)
    try:
        assert not transport.submit(image(10_000_000_000), True)
        assert transport.stats()['oversize_dropped'] == 1
    finally:
        assert transport.close()
