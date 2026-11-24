"""Loopback-only bounded HTTP ingress experiment; never imported by robot server.

This is deliberately a narrow protocol for fake-manager experiments, not a
general HTTP implementation. It is not a replacement for production's server.
Separate worker budgets prevent ordinary requests consuming cancellation slots;
untrusted clients can still saturate the cancellation lane itself.
"""
import hmac
import json
import socket
import threading
import time

MAX_HEADER = 8192
MAX_BODY = 2048


class InvalidRequest(Exception):
    pass


class Lane:
    def __init__(self, callback, token, *, capacity=2, deadline_s=0.8):
        if capacity < 1 or deadline_s <= 0 or not isinstance(token, str) or not token:
            raise ValueError('invalid lane configuration')
        self.callback, self.token, self.deadline_s = callback, token, deadline_s
        self.slots = threading.BoundedSemaphore(capacity)
        self.stopping = threading.Event()
        self._threads = set()
        self._guard = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(capacity + 4)
        self.sock.settimeout(.1)
        self.port = self.sock.getsockname()[1]
        self.acceptor = threading.Thread(target=self._accept, daemon=True)
        self.acceptor.start()

    def _accept(self):
        while not self.stopping.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            accepted_at = time.monotonic()
            if not self.slots.acquire(blocking=False):
                # Rejection is deliberately immediate and cannot spawn a thread.
                conn.close()
                continue
            worker = threading.Thread(target=self._serve, args=(conn, accepted_at), daemon=True)
            with self._guard:
                self._threads.add(worker)
            worker.start()

    @staticmethod
    def _read(conn, until, remaining, deadline):
        while True:
            if until is not None:
                at = remaining.find(until)
                if at >= 0:
                    if at + len(until) > MAX_HEADER:
                        raise InvalidRequest('headers too large')
                    return remaining[:at + len(until)], remaining[at + len(until):]
                if len(remaining) >= MAX_HEADER:
                    raise InvalidRequest('headers too large')
                size = min(4096, MAX_HEADER - len(remaining))
            else:
                need = int(remaining[0]) - len(remaining[1])
                if need <= 0:
                    return remaining[1][:int(remaining[0])], b''
                size = min(4096, need)
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError()
            conn.settimeout(left)
            chunk = conn.recv(size)
            if not chunk:
                raise InvalidRequest('connection closed')
            if until is None:
                remaining = (remaining[0], remaining[1] + chunk)
            else:
                remaining += chunk

    def _serve(self, conn, accepted_at):
        try:
            deadline = accepted_at + self.deadline_s
            raw, rest = self._read(conn, b'\r\n\r\n', b'', deadline)
            lines = raw[:-4].decode('ascii').split('\r\n')
            if len(lines) < 1 or lines[0] != 'POST /cancel HTTP/1.1':
                raise InvalidRequest('unsupported request')
            headers = {}
            for line in lines[1:]:
                name, sep, value = line.partition(':')
                name = name.strip().lower()
                if not sep or not name or name in headers:
                    raise InvalidRequest('bad header')
                headers[name] = value.strip()
            if not hmac.compare_digest(headers.get('authorization', ''), 'Bearer ' + self.token):
                self._reply(conn, 401, {'ok': False})
                return
            if 'transfer-encoding' in headers:
                raise InvalidRequest('transfer encoding unsupported')
            length = headers.get('content-length', '')
            if not length.isascii() or not length.isdigit() or len(length) > 5:
                raise InvalidRequest('invalid content length')
            count = int(length)
            if count > MAX_BODY:
                raise InvalidRequest('body too large')
            body, _ = self._read(conn, None, (count, rest), deadline)
            value = json.loads(body.decode('utf-8'))
            if not isinstance(value, dict) or set(value) != {'task_id'} or not isinstance(value['task_id'], str):
                raise InvalidRequest('invalid payload')
            # Callback duration is not bounded by input deadline; a stalled fake
            # manager consumes only this lane's worker, not proof of cancellation.
            self._reply(conn, 200, {'requested': bool(self.callback(value['task_id'])), 'stopped': False})
        except (OSError, TimeoutError, UnicodeError, ValueError, InvalidRequest):
            pass
        finally:
            conn.close()
            with self._guard:
                self._threads.discard(threading.current_thread())
            self.slots.release()

    @staticmethod
    def _reply(conn, code, obj):
        payload = json.dumps(obj).encode('ascii')
        reply = (f'HTTP/1.1 {code} Result\r\nContent-Type: application/json\r\n'
                 f'Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n').encode('ascii') + payload
        conn.sendall(reply)

    def close(self):
        self.stopping.set()
        self.sock.close()
        self.acceptor.join(timeout=2)
        with self._guard:
            threads = tuple(self._threads)
        for thread in threads:
            thread.join(timeout=self.deadline_s + .2)


class Experiment:
    """Two independent loopback ports: neither lane is an emergency stop."""
    def __init__(self, ordinary, cancel, token, *, capacity=2, deadline_s=.8):
        self.normal = Lane(ordinary, token, capacity=capacity, deadline_s=deadline_s)
        self.cancel = Lane(cancel, token, capacity=capacity, deadline_s=deadline_s)

    def close(self):
        self.normal.close()
        self.cancel.close()
