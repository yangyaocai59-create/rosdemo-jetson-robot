#!/usr/bin/env python3
"""Historical name of the detached pre-exec pipe implementation.

The supported LaunchPermit reuses this primitive in the task manager. Direct
construction remains an internal API, not an HTTP or motion authorization.

Allocate and publish this object before invoking spawn(): cancellation closes the
permit pipe even if a spawn adapter blocks after creating the child. Grant and
cancel are serialized; grant is irreversible and never proves execution or stop.
Only a trusted coordinator may select the absolute launcher and these arguments.
"""
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

_CHILD = str(Path(__file__).with_name('spawn_gate_candidate.py').resolve())
_MAX_LIFETIME_NS = 60_000_000_000


def _fixed_argv(launcher, operation, mapping=None):
    if not isinstance(launcher, str) or not os.path.isabs(launcher) or '\0' in launcher or len(launcher) > 4096:
        raise ValueError('trusted absolute launcher required')
    launcher = os.path.normpath(launcher)
    if operation == 'mapping-task':
        if mapping is not None or Path(launcher).name != 'room_mapper_managed':
            raise ValueError('fixed native prepared mapping executor required')
        return (launcher,)
    if operation == 'search':
        if mapping is not None:
            raise ValueError('search does not accept mapping options')
        return ('/bin/bash', launcher, 'search')
    if operation != 'mapping-adapter' or not isinstance(mapping, dict) or set(mapping) != {'output', 'mode', 'forward', 'left', 'right'}:
        raise ValueError('fixed search or validated mapping operation required')
    output = mapping['output']
    if not isinstance(output, str) or not os.path.isabs(output) or '\0' in output or len(output) > 4096:
        raise ValueError('absolute mapping output required')
    mode = mapping['mode']
    if mode not in ('room', 'rectangle'):
        raise ValueError('invalid mapping mode')
    sizes = [mapping[k] for k in ('forward', 'left', 'right')]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 20 for v in sizes) or sizes[0] <= 0 or sizes[2] <= 0:
        raise ValueError('invalid mapping extent')
    argv = ['/bin/bash', launcher, 'mapping-adapter', '--output', output, '--mode', mode]
    if mode == 'rectangle':
        for flag, value in zip(('--forward', '--left', '--right'), sizes):
            argv.extend((flag, str(value)))
    return tuple(argv)


class BoundSpawnGate:
    """One pending pipe; integration must serialize identity and ownership too.

    The caller must retain the gate under its independently accessible request
    guard before spawn, and invoke cancel while holding that same guard. Do not
    pass an untrusted executable. No method sends signals or infers stop.
    """
    def __init__(self, launcher, operation, deadline_ns, mapping=None):
        self.argv = _fixed_argv(launcher, operation, mapping)
        now = time.monotonic_ns()
        if type(deadline_ns) is not int or not now < deadline_ns <= now + _MAX_LIFETIME_NS:
            raise ValueError('bounded future monotonic deadline required')
        self.deadline_ns = deadline_ns
        self._lock = threading.Lock()
        self._state = 'pending'
        self._spawn_started = False
        self._process = None
        self._read_fd, self._write_fd = os.pipe2(os.O_CLOEXEC)

    @property
    def state(self):
        with self._lock:
            return self._state

    def _close_write_locked(self):
        if self._write_fd is not None:
            os.close(self._write_fd)
            self._write_fd = None

    def spawn(self, *, env, stdout, spawn=subprocess.Popen, pass_fds=()):
        if (type(pass_fds) is not tuple or len(pass_fds)>4
                or any(type(fd) is not int or fd<3 for fd in pass_fds) or len(set(pass_fds))!=len(pass_fds)):
            raise ValueError('bounded trusted inherited descriptors required')
        for fd in pass_fds:
            if fd in (self._read_fd,self._write_fd):raise ValueError('launch channel cannot be duplicated')
            os.fstat(fd)
        """Start inert child, return its original Popen; no permit is sent.

        Runtime adapters must implement subprocess.Popen semantics, especially
        pass_fds and start_new_session. The process can exit before this returns.
        """
        with self._lock:
            if self._spawn_started or self._state != 'pending':
                raise RuntimeError('gate already used or cancelled')
            if time.monotonic_ns() >= self.deadline_ns:
                self._state = 'expired'
                self._close_write_locked()
                os.close(self._read_fd)
                self._read_fd = None
                raise TimeoutError('gate deadline elapsed')
            self._spawn_started = True
            read_fd = self._read_fd
        command = [sys.executable, '-I', _CHILD, '--child', str(read_fd), str(self.deadline_ns), '--', *self.argv]
        try:
            process = spawn(command, env=env, pass_fds=(read_fd,*pass_fds), close_fds=True,
                            start_new_session=True, stdin=subprocess.DEVNULL,
                            stdout=stdout, stderr=subprocess.STDOUT)
        except BaseException:
            with self._lock:
                if self._state == 'pending':
                    self._state = 'spawn_failed'
                self._close_write_locked()
            raise
        finally:
            with self._lock:
                if self._read_fd is not None:
                    os.close(self._read_fd)
                    self._read_fd = None
        with self._lock:
            self._process = process
            if self._state == 'pending' and time.monotonic_ns() >= self.deadline_ns:
                self._state = 'expired'
                self._close_write_locked()
        return process

    def grant(self):
        """True only means one permit byte was sent before the local deadline."""
        with self._lock:
            if self._state != 'pending' or self._process is None:
                return False
            if time.monotonic_ns() >= self.deadline_ns:
                self._state = 'expired'
                self._close_write_locked()
                return False
            try:
                count = os.write(self._write_fd, b'\x01')
            except OSError:
                self._state = 'grant_failed'
                self._close_write_locked()
                return False
            self._state = 'granted' if count == 1 else 'grant_failed'
            self._close_write_locked()
            return self._state == 'granted'

    def cancel(self):
        """True revokes a pending permit; False includes already granted."""
        with self._lock:
            if self._state != 'pending':
                return False
            self._state = 'cancelled'
            self._close_write_locked()
            if not self._spawn_started:
                os.close(self._read_fd)
                self._read_fd = None
            return True

    close = cancel
