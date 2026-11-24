"""Stop and reap one audio process group created with start_new_session=True."""
import os
import signal
import subprocess
import time

from framework.authority_protocol import number


def group_gone(pid):
    """Read-only check after leader exit; never signal a possibly reused PGID."""
    try:os.killpg(pid,0)
    except ProcessLookupError:return True
    except PermissionError:return False
    return False


def _signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        pass


def terminate_and_reap(child, grace_s=0.7):
    """Terminate descendants too, including ones that have closed their pipes.

    Only use for a child whose process group we created and exclusively own.
    The sole owner must not reap the leader between TERM and KILL: keeping
    that PID allocated prevents signalling a reused numeric process group.
    A signal or leader exit alone never proves the descendants are gone.
    Normal return means the registered group was independently observed gone.
    """
    number(grace_s,'audio termination grace',minimum=0,maximum=3)
    pid=child.pid
    if type(pid) is not int or pid<=1:
        raise subprocess.SubprocessError('audio process identity unconfirmed')
    # communicate() may already have reaped a leader before timing out while
    # draining inherited pipes. Do not signal that numeric PGID afterwards.
    if child.returncode is None:
        try:owned=os.getpgid(pid)==pid
        except ProcessLookupError:owned=False
        if not owned:
            raise subprocess.SubprocessError('audio process group identity unconfirmed')
        _signal_group(pid,signal.SIGTERM)
        # No poll/wait/communicate in this grace window. This function is the
        # only reaper of its original Popen; even an exited leader stays pinned.
        time.sleep(grace_s)
        if child.returncode is not None:
            raise subprocess.SubprocessError('audio child reaped by another owner')
        _signal_group(pid,signal.SIGKILL)
    elif not group_gone(pid):
        raise subprocess.SubprocessError('audio process group cleanup unconfirmed')
    child.communicate(timeout=1)
    deadline=time.monotonic()+1
    while not group_gone(pid):
        if time.monotonic()>=deadline:
            raise subprocess.SubprocessError('audio process group cleanup unconfirmed')
        time.sleep(.01)
