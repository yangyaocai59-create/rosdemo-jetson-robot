"""Own one driver PID; never launch a replacement until that PID is reaped."""

import signal
import subprocess


class DriverProcess:
    def __init__(self, factory=subprocess.Popen):
        self.factory = factory
        self.child = None
        self.phase = None
        self.deadline = None
        self.last_exit = None
        self.forced_stops = 0

    @property
    def alive(self):
        return self.child is not None and self.child.poll() is None

    @property
    def pid(self):
        return self.child.pid if self.child is not None else None

    def start(self, command):
        if self.child is not None:
            raise RuntimeError('previous driver not reaped')
        self.child = self.factory(command, stdin=subprocess.DEVNULL)
        self.phase = None

    def _signal(self, sig):
        if self.alive:
            try:
                self.child.send_signal(sig)
            except ProcessLookupError:
                pass

    def begin_stop(self, now):
        if self.phase is None:
            self._signal(signal.SIGINT)
            self.phase = 'INT'
            self.deadline = now + 4.0  # SDK grab timeout is 2s.

    def stop_tick(self, now):
        if self.child is None:
            return True
        if not self.alive:
            self.last_exit = self.child.wait()
            self.child = None
            self.phase = None
            return True
        if self.phase is None:
            self.begin_stop(now)
        elif now >= self.deadline:
            if self.phase == 'INT':
                self._signal(signal.SIGTERM)
                self.phase = 'TERM'
                self.deadline = now + 1.0
                self.forced_stops += 1
            elif self.phase == 'TERM':
                self._signal(signal.SIGKILL)
                self.phase = 'KILL'
                self.deadline = now + 1.0
            elif self.phase == 'KILL':
                raise RuntimeError('driver PID did not exit after SIGKILL; refusing replacement')
        return False
