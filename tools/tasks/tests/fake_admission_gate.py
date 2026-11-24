"""Test-only gate for fake process objects; never use as a production gate."""
import subprocess
import threading

class FakeAdmissionGate:
    def __init__(self, launcher, operation, deadline_ns, mapping=None):
        self.lock = threading.Lock()
        self.state = 'pending'
        self.argv = ['/bin/bash', launcher, 'search' if operation == 'search' else 'mapping-adapter']
    def spawn(self, *, env, stdout, spawn):
        return spawn(self.argv, env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                     stderr=subprocess.STDOUT, start_new_session=True)
    def cancel(self):
        with self.lock:
            if self.state != 'pending': return False
            self.state = 'cancelled'
            return True
    close = cancel
    def grant(self):
        with self.lock:
            if self.state != 'pending': return False
            self.state = 'granted'
            return True
