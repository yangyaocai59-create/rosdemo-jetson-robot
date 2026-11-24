"""Bounded trusted-local Unix IPC for isolated motion authority integration.

Directory and socket are private to the current Unix user; same-user/root are
trusted. No CLI server startup, ROS connection or auto boot reconciliation.
"""
import fcntl
import os
from pathlib import Path
import socket
import stat
import struct
import threading
import hashlib
import secrets
from framework.authority_protocol import AuthorityError, MAX_PACKET, decode, encode, exact

_OPERATIONS = {
    'snapshot': set(),
    'reserve': {'task_id', 'task_context', 'readiness_verified', 'source_session', 'source'},
    'health': {'receipt', 'sequence', 'ready', 'context_digest'},
    'activate': {'receipt', 'launch_receipt', 'producer_quiescent'},
    'renew': {'receipt', 'sequence', 'service_generation'},
    'submit': {'receipt', 'sequence', 'source_session', 'generated_monotonic_s', 'linear', 'angular'},
    'revoke': {'task_id', 'reason'},
}
_MANAGER_OPERATIONS = frozenset(('reserve','health','activate','renew'))


class AuthorityServer:
    def __init__(self, directory, authority, *, capacity=8, manager_capability=None):
        self.directory = Path(directory)
        self.authority = authority
        if manager_capability is not None and (not isinstance(manager_capability,str)
                or len(manager_capability)!=64 or any(c not in '0123456789abcdef' for c in manager_capability)):
            raise ValueError('64-hex trusted manager capability required')
        # Not part of LeaseReceipt/snapshot/argv. Only the owning Manager gets
        # this in-memory capability; a producer receipt cannot renew itself.
        self.manager_capability = manager_capability or secrets.token_hex(32)
        if type(capacity) is not int or not 1 <= capacity <= 32:
            raise ValueError('invalid capacity')
        self.slots = threading.BoundedSemaphore(capacity)
        self.stop = threading.Event()
        self.workers = set()
        self.worker_lock = threading.Lock()
        self.listener = self.lockfile = self.thread = None
        self.path = self.directory/'authority.sock'
        self.bound_identity = None
        self.vehicle_lock = None

    def start(self):
        self.directory.mkdir(mode=0o700, parents=False, exist_ok=True)
        info = self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('private owned directory required')
        fd = os.open(self.directory/'authority.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        self.lockfile = os.fdopen(fd, 'r+')
        try:
            # Linux abstract socket bind is process-owned and independent of
            # per-service state directories. No stale filesystem lock removal.
            vehicle = hashlib.sha256(self.authority.robot_id.encode()).hexdigest()[:32]
            self.vehicle_lock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.vehicle_lock.bind('\0rosdemo-authority-'+str(os.getuid())+'-'+vehicle)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Never remove an existing socket/unknown owner automatically.
            self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.listener.bind(str(self.path))
            os.chmod(self.path, 0o600)
            self.bound_identity = self.path.lstat().st_ino
            self.listener.listen(8); self.listener.settimeout(.05)
            self.thread = threading.Thread(target=self._loop, name='local-authority', daemon=True)
            self.thread.start()
        except BaseException:
            self.close()
            raise
        return self

    def _loop(self):
        while not self.stop.is_set():
            try:
                channel, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            if not self.slots.acquire(blocking=False):
                channel.close(); continue
            worker = threading.Thread(target=self._serve, args=(channel,), daemon=True)
            with self.worker_lock:
                self.workers.add(worker)
            worker.start()

    def _serve(self, channel):
        try:
            channel.settimeout(.2)
            _, uid, _ = struct.unpack('3i', channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                raise AuthorityError('PEER_NOT_AUTHORIZED')
            raw, _, flags, _ = channel.recvmsg(MAX_PACKET)
            if flags & socket.MSG_TRUNC:
                raise ValueError('packet truncated')
            message = decode(raw)
            if not isinstance(message,dict) or type(message.get('schema_version')) is not int:
                raise ValueError('unknown IPC schema')
            version=message['schema_version']
            if version==1:
                exact(message, ('schema_version', 'operation', 'arguments'))
                capability=None
            elif version==2:
                exact(message, ('schema_version', 'operation', 'arguments','manager_capability'))
                capability=message['manager_capability']
            else:
                raise ValueError('unknown IPC schema')
            operation = message['operation']
            if not isinstance(operation, str) or operation not in _OPERATIONS:
                raise ValueError('unsupported IPC operation')
            if operation in _MANAGER_OPERATIONS and (not isinstance(capability,str)
                    or not secrets.compare_digest(capability,self.manager_capability)):
                raise AuthorityError('MANAGER_CAPABILITY_REQUIRED')
            arguments = exact(message['arguments'], _OPERATIONS[operation])
            result = getattr(self.authority, operation)(**arguments)
            reply = {'ok': True, 'result': result}
        except AuthorityError as exc:
            reply = {'ok': False, 'code': exc.code}
        except (ValueError, TypeError, KeyError, OSError):
            reply = {'ok': False, 'code': 'AUTHORITY_PROTOCOL_INVALID'}
        except Exception:
            reply = {'ok': False, 'code': 'AUTHORITY_INTERNAL_ERROR'}
        try:
            channel.sendall(encode(reply))
        except OSError:
            pass
        finally:
            channel.close()
            self.slots.release()
            with self.worker_lock:
                self.workers.discard(threading.current_thread())

    def close(self):
        self.stop.set()
        if self.listener:
            self.listener.close()
        if self.thread:
            self.thread.join(timeout=.3)
        with self.worker_lock:
            workers = list(self.workers)
        for worker in workers:
            worker.join(timeout=.25)
        if self.bound_identity is not None:
            try:
                if self.path.lstat().st_ino == self.bound_identity:
                    self.path.unlink()
            except FileNotFoundError:
                pass
        if self.lockfile:
            self.lockfile.close(); self.lockfile = None
        if self.vehicle_lock:
            self.vehicle_lock.close(); self.vehicle_lock = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *args):
        self.close()


class AuthorityClient:
    def __init__(self, socket_path, *, timeout_s=.15, manager_capability=None):
        self.path = str(socket_path)
        if type(timeout_s) not in (int, float) or not .01 <= timeout_s <= 1:
            raise ValueError('bounded IPC timeout required')
        self.timeout = timeout_s
        self.manager_capability = manager_capability

    def call(self, operation, **arguments):
        if operation in _MANAGER_OPERATIONS and self.manager_capability is None:
            raise AuthorityError('MANAGER_CAPABILITY_REQUIRED')
        message={'schema_version':1,'operation':operation,'arguments':arguments}
        if self.manager_capability is not None:
            message.update(schema_version=2,manager_capability=self.manager_capability)
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
            channel.settimeout(self.timeout)
            channel.connect(self.path)
            _,uid,_=struct.unpack('3i',channel.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=os.getuid():raise AuthorityError('AUTHORITY_PEER_NOT_AUTHORIZED')
            channel.sendall(encode(message))
            raw, _, flags, _ = channel.recvmsg(MAX_PACKET)
            if flags & socket.MSG_TRUNC:
                raise ValueError('oversized IPC response')
            reply = decode(raw)
        if not isinstance(reply, dict) or type(reply.get('ok')) is not bool:
            raise ValueError('invalid authority response')
        if reply['ok'] is not True:
            raise AuthorityError(reply.get('code', 'AUTHORITY_UNAVAILABLE'))
        return reply['result']
