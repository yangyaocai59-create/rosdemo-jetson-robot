"""Bounded, motion-free consistency checks for a return destination.

The SLAM parameter only describes its configured map prefix. Hashing the PGM
checks the current disk file against the mission's starting evidence; neither
observation proves the contents of SLAM's in-memory pose graph or map.
"""
import hashlib
import os
from pathlib import Path
import queue
import stat
import threading
import time


class MapIdentityError(RuntimeError):
    pass


def verify_slam_parameters(values, expected_prefix):
    try:
        if (len(values) != 2 or values[0].type != 4 or values[1].type != 4
                or not values[0].string_value or values[1].string_value != 'localization'
                or Path(values[0].string_value).resolve() != Path(expected_prefix).resolve()):
            raise MapIdentityError('SLAM configured map prefix or mode changed')
    except (AttributeError, TypeError, ValueError, OSError) as exc:
        raise MapIdentityError('SLAM map parameters unavailable or invalid') from exc


def _disk_digest(path):
    # Ensure the file was not replaced or modified during this sample.
    with open(path, 'rb') as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise MapIdentityError('Map PGM is not a regular file')
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
        after = os.fstat(source.fileno())
        current = os.stat(path)
    identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    if identity(before) != identity(after) or identity(after) != identity(current):
        raise MapIdentityError('Map PGM changed while being read')
    return digest.hexdigest()


def verify_disk_digest(path, expected, spin, timeout_s=5.0, digest_fn=_disk_digest):
    """Read in a daemon worker so an I/O stall cannot stall the ROS heartbeat.

    `spin` stays in the calling thread and checks the existing safety guard.
    A timed-out worker has no access to ROS or control state and its late result
    is discarded; no retry, map mutation, or movement is issued here.
    """
    if not isinstance(expected, str) or len(expected) != 64:
        raise MapIdentityError('Starting map digest unavailable')
    result = queue.Queue(maxsize=1)
    def run():
        try:
            result.put((True, digest_fn(path)))
        except Exception as exc:
            result.put((False, exc))
    deadline = time.monotonic() + timeout_s
    threading.Thread(target=run, name='return-map-fingerprint', daemon=True).start()
    while True:
        if time.monotonic() >= deadline:
            raise MapIdentityError('Map PGM fingerprint timed out')
        try:
            ok, value = result.get_nowait()
        except queue.Empty:
            spin(.03)
            continue
        if not ok:
            raise MapIdentityError('Map PGM fingerprint unavailable') from value
        if value != expected:
            raise MapIdentityError('Map PGM differs from mission start')
        return value
