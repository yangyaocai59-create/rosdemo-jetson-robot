"""Bounded, authenticated service timing data; never records request contents."""
from collections import deque
from contextlib import contextmanager
import threading
import time
import uuid


class ManagerBusy(Exception):
    """A read could not obtain a current task snapshot within its budget."""


class ServiceDiagnostics:
    def __init__(self, routes, limit=128):
        self._routes = frozenset(routes)
        self._lock = threading.Lock()
        self._local = threading.local()
        self._requests = deque(maxlen=limit)
        self._poll = {'last_started_unix_s': None, 'last_completed_unix_s': None,
                      'last_duration_s': None, 'last_error_type': None}

    def begin(self, method, path):
        # Unknown paths, query strings, bodies and headers can contain secrets.
        self._local.request = {'id': uuid.uuid4().hex, 'method': method,
            'route': path if path in self._routes else '<other>',
            'started_unix_s': time.time(), '_started': time.monotonic(),
            'status': None, 'lock_wait_s': 0.0, 'probe_s': 0.0}

    def response(self, status):
        item = getattr(self._local, 'request', None)
        if item is not None:
            item['status'] = status

    def end(self):
        item = getattr(self._local, 'request', None)
        if item is None:
            return
        item['duration_s'] = round(time.monotonic() - item.pop('_started'), 6)
        item['finished_unix_s'] = time.time()
        item['lock_wait_s'] = round(item['lock_wait_s'], 6)
        item['probe_s'] = round(item['probe_s'], 6)
        with self._lock:
            self._requests.append(item)
        del self._local.request

    @contextmanager
    def measure_probe(self):
        started = time.monotonic()
        try:
            yield
        finally:
            item = getattr(self._local, 'request', None)
            if item is not None:
                item['probe_s'] += time.monotonic() - started

    @contextmanager
    def manager_lock(self, lock, timeout=None):
        started = time.monotonic()
        acquired = lock.acquire() if timeout is None else lock.acquire(timeout=timeout)
        item = getattr(self._local, 'request', None)
        if item is not None:
            item['lock_wait_s'] += time.monotonic() - started
        if not acquired:
            raise ManagerBusy('任务状态正忙，当前状态不可确认，请稍后刷新；不要重复提交任务')
        try:
            yield
        finally:
            lock.release()

    def poll_started(self):
        with self._lock:
            self._poll['last_started_unix_s'] = time.time()

    def poll_finished(self, started, error=None):
        with self._lock:
            self._poll.update(last_completed_unix_s=time.time(),
                last_duration_s=round(time.monotonic() - started, 6),
                last_error_type=type(error).__name__ if error else None)

    def snapshot(self):
        with self._lock:
            return {'schema_version': 1, 'poll': dict(self._poll),
                    'requests': [dict(row) for row in self._requests],
                    'note': '仅记录受限路由和耗时；不包含请求内容或口令。轮询完成时间不代表设备就绪或停车。',
                    'motion_submitted': False}


def poll_manager(manager, stop_event, diagnostics, interval=0.5):
    """Run blocking manager polls away from the HTTP accept loop."""
    while not stop_event.is_set():
        started = time.monotonic()
        diagnostics.poll_started()
        error = None
        try:
            manager.poll()
        except Exception as exc:
            error = exc
        finally:
            diagnostics.poll_finished(started, error)
        stop_event.wait(interval)
