import signal

import pytest

from rosdemo_lidar.process import DriverProcess


class Child:
    pid = 12345

    def __init__(self):
        self.code = None
        self.signals = []
        self.waited = False

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)

    def wait(self):
        assert self.code is not None
        self.waited = True
        return self.code


def owner():
    child = Child()
    return DriverProcess(factory=lambda *a, **kw: child), child


def test_normal_sigint_exit_is_reaped_before_restart():
    p, child = owner()
    p.start(['fake-driver'])
    assert p.alive
    p.begin_stop(0)
    p.begin_stop(1)
    assert child.signals == [signal.SIGINT]
    with pytest.raises(RuntimeError):
        p.start(['must-not-overlap'])
    child.code = 0
    assert p.stop_tick(1)
    assert child.waited and p.child is None
    assert p.last_exit == 0 and p.forced_stops == 0
    p.start(['replacement'])


def test_exited_child_still_needs_reaping():
    p, child = owner()
    p.start(['fake-driver'])
    child.code = 255
    assert not p.alive
    with pytest.raises(RuntimeError):
        p.start(['must-not-overlap'])
    p.begin_stop(0)
    assert child.signals == []
    assert p.stop_tick(0)
    assert p.last_exit == 255


def test_bounded_escalation_and_refuse_unreaped_pid():
    p, child = owner()
    p.start(['fake-driver'])
    p.begin_stop(0)
    assert not p.stop_tick(3.99)
    assert not p.stop_tick(4)
    assert child.signals == [signal.SIGINT, signal.SIGTERM]
    assert not p.stop_tick(5)
    assert child.signals[-1] == signal.SIGKILL
    with pytest.raises(RuntimeError):
        p.stop_tick(6)
    with pytest.raises(RuntimeError):
        p.start(['must-not-overlap'])
    assert p.forced_stops == 1


def test_no_child_cleanup_and_spawn_failure():
    p = DriverProcess()
    p.begin_stop(0)
    assert p.stop_tick(0)

    def failed(*args, **kwargs):
        raise OSError('executable missing')

    p = DriverProcess(factory=failed)
    with pytest.raises(OSError):
        p.start(['missing'])
    assert p.child is None
