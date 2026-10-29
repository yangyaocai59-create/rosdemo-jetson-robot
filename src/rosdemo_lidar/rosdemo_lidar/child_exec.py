"""Linux parent-death guard before exec; does not fork an extra driver process."""

import ctypes
import os
import signal
import sys


def main():
    expected_parent = int(sys.argv[1])
    if os.getppid() != expected_parent:
        raise RuntimeError('supervisor already exited')
    # PR_SET_PDEATHSIG: ask the official driver to exit if its owner dies.
    if ctypes.CDLL(None, use_errno=True).prctl(1, int(signal.SIGINT), 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), 'PR_SET_PDEATHSIG failed')
    if os.getppid() != expected_parent:
        raise RuntimeError('supervisor exited while arming parent-death signal')
    os.execv(sys.argv[2], sys.argv[2:])


if __name__ == '__main__':
    main()
