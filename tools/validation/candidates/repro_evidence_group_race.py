#!/usr/bin/env python3
"""Historical model of pre-fix evidence-job group signalling; no operating-system signals.

Run directly, not as an acceptance test. The fake process is recycled in the
window between poll() and killpg(); a second model covers a reaped leader with
descendants. This historical model predates the sole-reaper fix; it is not a test of the current implementation.
"""
import threading



class HistoricalJob:
    def __init__(self, process, signal_group):
        self.process=process
        self.signal_group=signal_group

    def cancel(self):
        if self.process.poll() is not None:return
        self.signal_group(self.process.pid, 9)


class FakeProcess:
    pid = 234567

    def __init__(self, exited):
        self.exited = exited

    def poll(self):
        return 0 if self.exited else None




def main():
    calls = []
    before_kill = threading.Event()
    allow_kill = threading.Event()
    process = FakeProcess(False)

    def fake_killpg(pgid, sig):
        before_kill.set()
        if not allow_kill.wait(2):
            raise RuntimeError('test synchronization timed out')
        calls.append((pgid, sig, process.exited))

    try:
        task = threading.Thread(target=HistoricalJob(process,fake_killpg).cancel)
        task.start()
        if not before_kill.wait(2):
            raise RuntimeError('cancel never reached group signal')
        # Model a different thread reaping the leader at this exact boundary.
        process.exited = True
        allow_kill.set()
        task.join(2)
        assert not task.is_alive() and calls and calls[0][2]
        calls.clear()
        # If the leader was already reaped, cancellation intentionally sends
        # no group signal even when a descendant might still exist.
        HistoricalJob(FakeProcess(True),fake_killpg).cancel()
        assert calls == []
    finally:
        allow_kill.set()

    print('MODELED: leader can be reaped before killpg; old PGID may be reused')
    print('MODELED: reaped leader causes group cleanup to be skipped')
    print('No OS processes, signals, ROS nodes, or devices were used.')


if __name__ == '__main__':
    main()
