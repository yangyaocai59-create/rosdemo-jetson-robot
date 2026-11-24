#!/usr/bin/env python3
"""Isolated lease experiment: fixed file-writing fixture, NEVER robot control.

There is no arbitrary executable, ROS interface, or production integration.
An untrusted/same-user process is outside this experiment's threat model.
"""
import json
import os
from pathlib import Path
import select
import secrets
import socket
import subprocess
import sys
import time

_SCRIPT = str(Path(__file__).resolve())
_INTERVAL_NS = 300_000_000
_PACKET_MAX = 4096


def _send(sock, message):
    sock.send(json.dumps(message, separators=(',', ':')).encode())


def _receive(sock):
    packet = sock.recv(_PACKET_MAX)
    if not packet:
        return None
    try:
        value = json.loads(packet)
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class LeaseLab:
    """Test-only controller handle; acknowledgment does not prove real stop."""
    def __init__(self, marker_file):
        self.identity = secrets.token_hex(16)
        owner, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        owner.settimeout(3)
        try:
            self.process = subprocess.Popen(
                [sys.executable, '-I', _SCRIPT, '--guard', str(child.fileno()),
                 self.identity, str(marker_file)],
                pass_fds=(child.fileno(),), close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True)
        except BaseException:
            owner.close()
            raise
        finally:
            child.close()
        self.socket = owner
        self.sequence = 0

    def start(self):
        _send(self.socket, {'kind': 'grant', 'identity': self.identity})
        return _receive(self.socket)

    def refresh(self):
        self.sequence += 1
        _send(self.socket, {'kind': 'refresh', 'identity': self.identity,
                            'sequence': self.sequence})

    def revoke(self):
        _send(self.socket, {'kind': 'revoke', 'identity': self.identity})
        return _receive(self.socket)

    def close(self):
        self.socket.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=3)


def _actuator(fd, marker_file):
    """Fixed fake actuator writes timestamps; EOF/expiry always disarms it."""
    channel = socket.socket(fileno=fd)
    deadline = 0
    sequence = -1
    next_tick = 0
    try:
        with open(marker_file, 'a', encoding='utf-8') as marker:
            while True:
                now = time.monotonic_ns()
                timeout = max(0, min(.02, (deadline-now)/1e9)) if deadline else .02
                readable, _, _ = select.select([channel], [], [], timeout)
                # A queued renewal cannot revive an already-expired local lease.
                if deadline and time.monotonic_ns() >= deadline:
                    return 0
                if readable:
                    msg = _receive(channel)
                    if msg is None or msg.get('kind') == 'stop':
                        return 0
                    if (msg.get('kind') == 'lease' and type(msg.get('deadline_ns')) is int
                            and type(msg.get('sequence')) is int and msg['sequence'] > sequence
                            and msg['deadline_ns'] > time.monotonic_ns()):
                        deadline, sequence = msg['deadline_ns'], msg['sequence']
                now = time.monotonic_ns()
                if deadline and now >= deadline:
                    return 0
                if deadline and now >= next_tick:
                    # This file write is an intentionally harmless fake effect.
                    marker.write(json.dumps({'at_ns': now, 'sequence': sequence}) + '\n')
                    marker.flush()
                    next_tick = now + 20_000_000
    finally:
        channel.close()


def _guard(fd, identity, marker_file):
    """Independent monitor. Explicit revocation/owner EOF closes fake lease."""
    owner = socket.socket(fileno=fd)
    monitor, actuator = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    worker = None
    deadline = 0
    sequence = 0
    outcome = 'owner_lost'
    try:
        while True:
            now = time.monotonic_ns()
            if deadline and now >= deadline:
                outcome = 'lease_expired'
                break
            timeout = min(.02, max(0, (deadline-now)/1e9)) if deadline else .02
            readable, _, _ = select.select([owner], [], [], timeout)
            if not readable:
                continue
            msg = _receive(owner)
            if msg is None:
                break
            # Reading a packet must not revive a lease which expired while the
            # monitor was waiting or was descheduled.
            if deadline and time.monotonic_ns() >= deadline:
                outcome = 'lease_expired'
                break
            if msg.get('identity') != identity:
                continue
            kind = msg.get('kind')
            if kind == 'grant' and worker is None:
                worker = subprocess.Popen(
                    [sys.executable, '-I', _SCRIPT, '--actuator', str(actuator.fileno()),
                     str(marker_file)], pass_fds=(actuator.fileno(),), close_fds=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True)
                actuator.close()
                deadline = time.monotonic_ns() + _INTERVAL_NS
                _send(monitor, {'kind': 'lease', 'deadline_ns': deadline, 'sequence': sequence})
                _send(owner, {'status': 'granted', 'worker_pid': worker.pid})
            elif kind == 'refresh' and worker is not None:
                proposed = msg.get('sequence')
                if type(proposed) is int and proposed > sequence:
                    sequence = proposed
                    deadline = time.monotonic_ns() + _INTERVAL_NS
                    _send(monitor, {'kind': 'lease', 'deadline_ns': deadline, 'sequence': sequence})
            elif kind == 'revoke':
                outcome = 'revoked'
                break
    except (OSError, ValueError):
        outcome = 'channel_failure'
    finally:
        if worker is not None:
            try:
                _send(monitor, {'kind': 'stop'})
            except OSError:
                pass
        monitor.close()
        actuator.close()
        stopped = worker is None
        if worker is not None:
            try:
                stopped = worker.wait(timeout=1) == 0
            except subprocess.TimeoutExpired:
                # A stuck fake process is not a confirmed stop.
                stopped = False
        try:
            _send(owner, {'status': outcome, 'fake_process_exited': stopped})
        except OSError:
            pass
        owner.close()
    return 0


def _main():
    if len(sys.argv) == 5 and sys.argv[1] == '--guard':
        return _guard(int(sys.argv[2]), sys.argv[3], sys.argv[4])
    if len(sys.argv) == 4 and sys.argv[1] == '--actuator':
        return _actuator(int(sys.argv[2]), sys.argv[3])
    return 2


if __name__ == '__main__':
    raise SystemExit(_main())
