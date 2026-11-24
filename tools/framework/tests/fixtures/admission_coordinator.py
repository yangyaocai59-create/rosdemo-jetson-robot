"""Offline test-only admission protocol; it is not a robot task entry point.

Its sole target is the adjacent inert marker fixture. No caller-supplied argv,
ROS client, robot process, device, or production manager is reachable here.
The injected factory is test instrumentation, not a security boundary.
"""
import hmac
from pathlib import Path
import sys
import threading
import time


class InertAdmission:
    def __init__(self, request_id, owner_nonce, marker, deadline_ns, gate_factory):
        if not isinstance(request_id, str) or not request_id or not isinstance(owner_nonce, str) or not owner_nonce:
            raise ValueError('test identity required')
        self._request_id = request_id
        self._owner_nonce = owner_nonce
        self._deadline = deadline_ns
        self._factory = gate_factory
        self._marker = str(Path(marker))
        self._gate = None
        self._lock = threading.Lock()
        self._state = 'new'

    def spawn(self):
        with self._lock:
            if self._state != 'new':
                return self._state
            if time.monotonic_ns() >= self._deadline:
                self._state = 'expired'
                return self._state
            self._state = 'spawning'
        target = str(Path(__file__).with_name('admission_inert_child.py').resolve())
        argv = (sys.executable, '-I', target, self._marker)
        try:
            gate = self._factory(argv, self._deadline)
        except Exception:
            with self._lock:
                if self._state == 'spawning':
                    self._state = 'spawn_failed'
                return self._state
        with self._lock:
            self._gate = gate
            if self._state == 'cancelled':
                gate.cancel()
            elif time.monotonic_ns() >= self._deadline:
                gate.cancel()
                self._state = 'expired'
            else:
                self._state = 'pending'
            return self._state

    def commit(self):
        with self._lock:
            if self._state != 'pending':
                return self._state
            if time.monotonic_ns() >= self._deadline:
                self._gate.cancel()
                self._state = 'expired'
            elif self._gate.grant():
                self._state = 'committed'
            else:
                self._state = 'grant_failed'
            return self._state

    def cancel(self, request_id, owner_nonce):
        with self._lock:
            if (not isinstance(request_id, str) or not isinstance(owner_nonce, str)
                    or not hmac.compare_digest(request_id, self._request_id)
                    or not hmac.compare_digest(owner_nonce, self._owner_nonce)):
                return 'identity_mismatch'
            if self._state == 'committed':
                # This does not stop an already-executing child or prove stop.
                return 'committed_stop_unconfirmed'
            if self._state in ('new', 'spawning', 'pending'):
                if self._gate is not None:
                    self._gate.cancel()
                self._state = 'cancelled'
            return self._state
