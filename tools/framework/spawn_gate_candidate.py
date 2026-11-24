#!/usr/bin/env python3
"""Legacy standalone permit candidate and shared pre-exec child waiter.

The SpawnGate class remains an isolated experiment. The _child waiter is also
used by supported LaunchPermit; neither component authorizes wheel motion.

Only a trusted local coordinator may construct the immutable, pre-authorized
argv. This primitive does not validate task admission and is not a security
boundary against another process with the same OS privileges. It creates a
new session for its own child; it never signals other process groups.

Grant is a one-way commit. Cancellation after grant cannot recall a byte the
child may already have read and does not stop an executing process. A real
integration additionally requires the existing controller/base safety gates,
goal cancellation, and independently verified wheel stop and handoff.
"""
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
import time


_PERMIT = b'\x01'
_MAX_LIFETIME_NS = 600_000_000_000


def _validated_argv(argv):
    if (not isinstance(argv, (tuple, list)) or not argv or len(argv) > 64
            or any(not isinstance(item, str) or not item or '\0' in item or len(item) > 4096 for item in argv)
            or not os.path.isabs(argv[0])):
        raise ValueError('trusted fixed argv must contain an absolute executable and bounded strings')
    return tuple(argv)


class SpawnGate:
    """Own one pipe and one child; pending cancellation closes only our pipe."""
    def __init__(self, argv, deadline_ns):
        argv = _validated_argv(argv)
        now = time.monotonic_ns()
        if type(deadline_ns) is not int or not now < deadline_ns <= now + _MAX_LIFETIME_NS:
            raise ValueError('deadline must be a bounded future monotonic nanosecond value')
        self.deadline_ns = deadline_ns
        self.argv = argv
        self._lock = threading.Lock()
        self._state = 'pending'
        self._write_fd = None
        read_fd, write_fd = os.pipe2(os.O_CLOEXEC)
        try:
            # O_CLOEXEC is set on both ends; pass_fds is the sole exception
            # needed to carry the read end through the interpreter's exec.
            command = [sys.executable, '-I', str(Path(__file__).resolve()), '--child',
                       str(read_fd), str(deadline_ns), '--', *argv]
            self.process = subprocess.Popen(command, pass_fds=(read_fd,), close_fds=True,
                                            start_new_session=True, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._write_fd = write_fd
        except BaseException:
            os.close(write_fd)
            raise
        finally:
            os.close(read_fd)

    def _close_write(self):
        if self._write_fd is not None:
            os.close(self._write_fd)
            self._write_fd = None

    def grant(self):
        """One commit before deadline. True means sent, not that exec succeeded."""
        with self._lock:
            if self._state != 'pending':
                return False
            if time.monotonic_ns() >= self.deadline_ns:
                self._state = 'expired';self._close_write()
                return False
            try:
                sent = os.write(self._write_fd, _PERMIT)
            except (BrokenPipeError, OSError):
                self._state = 'failed';self._close_write()
                return False
            self._state = 'granted' if sent == len(_PERMIT) else 'failed'
            self._close_write()
            return self._state == 'granted'

    def cancel(self):
        """Reject pending permission; False means already committed/closed."""
        with self._lock:
            if self._state != 'pending':
                return False
            self._state = 'cancelled';self._close_write()
            return True

    def close(self):
        """Close a pending gate; this never claims an active process stopped."""
        return self.cancel()


def _child(read_fd, deadline_ns, argv):
    # pass_fds makes the descriptor inheritable for this interpreter startup;
    # immediately restore CLOEXEC, and close it before the final exec.
    os.set_inheritable(read_fd, False)
    try:
        while True:
            remaining_ns = deadline_ns - time.monotonic_ns()
            if remaining_ns <= 0:
                return 124
            try:
                ready, _, _ = select.select([read_fd], [], [], remaining_ns / 1e9)
            except InterruptedError:
                continue
            if not ready:
                return 124
            token = os.read(read_fd, 2)
            if token != _PERMIT:
                return 125  # EOF or invalid data is not a permit.
            if time.monotonic_ns() >= deadline_ns:
                return 124
            break
    finally:
        os.close(read_fd)
    # Deadline is checked immediately before exec. Scheduling between the
    # check and exec is not atomic; downstream motion authority remains gated.
    os.execv(argv[0], argv)


def _main():
    if len(sys.argv) < 6 or sys.argv[1] != '--child' or sys.argv[4] != '--':
        return 126
    try:
        fd = int(sys.argv[2]);deadline_ns = int(sys.argv[3]);argv = _validated_argv(sys.argv[5:])
        if fd < 3 or deadline_ns <= 0:
            return 126
        return _child(fd, deadline_ns, argv)
    except (OSError, ValueError, OverflowError):
        return 126


if __name__ == '__main__':
    raise SystemExit(_main())
