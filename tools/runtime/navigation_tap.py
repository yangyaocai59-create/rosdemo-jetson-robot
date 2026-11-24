"""Task-owned lifecycle for the fixed, read-only C++ velocity metadata tap.

This does not launch Nav2, publish Twist, create a motion owner or prove source
quiescence. The existing Manager owns the stop Event; a dedicated reaper owns
this one Popen. No lifecycle method signals an unregistered/global process.
"""
import hashlib
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import subprocess
import threading
import time
from framework.authority_protocol import AuthorityError, identifier, number


def observation_topics(raw, guarded, sample):
    topics = (raw, guarded, sample)
    if (any(not isinstance(t, str) or re.fullmatch(r'/(?:[A-Za-z_][A-Za-z0-9_]*)(?:/[A-Za-z_][A-Za-z0-9_]*)*', t) is None
            or t == '/cmd_vel' for t in topics) or len(set(topics)) != 3):
        raise ValueError('three distinct pre-final observation topics required')
    return topics


def tap_command(attestation, *, source_session, tap_instance_id, raw_topic, guarded_topic, sample_topic):
    """Trusted installed receipt; verify fixed binary bytes again before spawn."""
    if (not isinstance(attestation, dict) or attestation.get('attestation') != 'launcher_attested'
            or attestation.get('component') != 'velocity_source_tap'):
        raise ValueError('installed velocity tap receipt required')
    path = Path(attestation.get('executable', ''))
    if not path.is_absolute() or path.name != 'velocity_source_tap' or path.is_symlink():
        raise ValueError('fixed regular installed tap executable required')
    before = path.stat()
    if not stat.S_ISREG(before.st_mode) or not before.st_mode & 0o111 or before.st_size > 32*1024*1024:
        raise ValueError('bounded executable tap required')
    with path.open('rb') as stream: hashed = hashlib.sha256(stream.read()).hexdigest()
    after = path.stat()
    identity = lambda value: (value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
    if identity(before) != identity(after) or hashed != attestation.get('sha256'):
        raise ValueError('installed tap changed')
    identifier(source_session);identifier(tap_instance_id)
    raw_topic,guarded_topic,sample_topic = observation_topics(raw_topic,guarded_topic,sample_topic)
    return [str(path),'--ros-args','-p','source_session:='+source_session,'-p','tap_instance_id:='+tap_instance_id,
        '-p','raw_topic:='+raw_topic,'-p','guarded_topic:='+guarded_topic,'-p','sample_topic:='+sample_topic,
        '-r','__node:=foundation_tap_'+tap_instance_id]


class OwnedReadOnlyTap:
    def __init__(self, attestation, *, source_session, raw_topic='/navigation/cmd_vel_raw',
                 guarded_topic='/navigation/cmd_vel_scan_guarded', spawn=subprocess.Popen,
                 graph_ready, attach, detach, clock=time.monotonic, startup_timeout_s=5.,
                 sample_prefix='/navigation/lease_observations',sample_topic=None):
        self.instance = secrets.token_hex(12)
        self.sample_topic = sample_prefix+'/tap_'+self.instance if sample_topic is None else sample_topic
        self.command = tap_command(attestation, source_session=source_session,tap_instance_id=self.instance,
            raw_topic=raw_topic,guarded_topic=guarded_topic,sample_topic=self.sample_topic)
        if not all(callable(p) for p in (spawn,graph_ready,attach,detach)):
            raise ValueError('trusted tap lifecycle ports required')
        self.spawn,self.graph_ready,self.attach,self.detach = spawn,graph_ready,attach,detach
        self.clock=clock;self.timeout=number(startup_timeout_s,'tap discovery timeout',minimum=.1,maximum=10.)
        self.process=None;self.thread=None;self.stop=None;self.lock=threading.Lock()
        self.ready_event=threading.Event();self.done=threading.Event()
        self.state='NEW';self.reason=None;self.group_gone=None;self.attached=False;self.graph_seen=None
        self.source_session=identifier(source_session)

    def start(self, stop_event):
        if not isinstance(stop_event,threading.Event):raise ValueError('owned source stop Event required')
        with self.lock:
            if self.state!='NEW':raise AuthorityError('TAP_LIFECYCLE_ALREADY_STARTED')
            self.state='STARTING';self.stop=stop_event
            self.thread=threading.Thread(target=self._run,daemon=True,name='read-only-navigation-tap')
            self.thread.start()
        return self

    def wait_ready(self):
        # Preparation waits outside the Manager cancellation/state lock.
        if not self.ready_event.wait(self.timeout+.5) or not self.ready():
            if self.stop is not None:self.stop.set()
            raise AuthorityError(self.reason or 'TAP_STARTUP_UNCONFIRMED')
        return self.snapshot()

    def _run(self):
        try:
            if self.stop.is_set():raise AuthorityError('TAP_PREPARATION_CANCELLED')
            process=self.spawn(self.command,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,start_new_session=True,close_fds=True)
            with self.lock:self.process=process
            if process.poll() is not None or os.getpgid(process.pid)!=process.pid:
                raise AuthorityError('TAP_PROCESS_UNVERIFIED')
            deadline=self.clock()+self.timeout
            attached=False
            while not self.stop.is_set():
                if process.poll() is not None:raise AuthorityError('TAP_PROCESS_EXITED')
                healthy=self.graph_ready(self)
                checked=self.clock()
                if self.stop.is_set():break
                if not attached and checked>=deadline:raise AuthorityError('TAP_GRAPH_TIMEOUT')
                if healthy is not True:
                    if attached:raise AuthorityError('TAP_GRAPH_CHANGED')
                    if checked>=deadline:raise AuthorityError('TAP_GRAPH_TIMEOUT')
                else:
                    if not attached:
                        # The trusted detach port is idempotent even when
                        # attach failed after allocating only some resources.
                        with self.lock:self.attached=True
                        self.attach(self);attached=True
                        if self.stop.is_set():break
                        if self.clock()>=deadline:raise AuthorityError('TAP_ATTACH_TIMEOUT')
                        with self.lock:self.attached=True;self.state='READY';self.graph_seen=self.clock()
                        self.ready_event.set()
                    with self.lock:self.graph_seen=checked
                self.stop.wait(.02)
        except BaseException as exc:
            with self.lock:self.reason=getattr(exc,'code','TAP_LIFECYCLE_FAILED')
            self.stop.set()
        finally:
            with self.lock:self.state='STOPPING'
            self.ready_event.set()
            try:
                if self.attached:self.detach(self)
            except Exception:
                with self.lock:self.reason=self.reason or 'TAP_DETACH_UNCONFIRMED'
            self._reap()
            with self.lock:self.state='CLOSED' if self.group_gone is True and self.reason is None else 'UNRESOLVED'
            self.done.set()

    def _reap(self):
        process=self.process
        if process is None:
            self.group_gone=True;return
        try:
            # Signal only while this registered, unreaped leader is alive.
            # After normal leader exit, do not kill a possibly reused PGID.
            if process.poll() is None:
                os.killpg(process.pid,signal.SIGTERM)
                try:process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    if process.poll() is None:os.killpg(process.pid,signal.SIGKILL)
            process.wait(timeout=1.)
            try:os.killpg(process.pid,0)
            except ProcessLookupError:self.group_gone=True
            else:self.group_gone=False
        except (OSError,subprocess.TimeoutExpired):self.group_gone=False
        if not self.group_gone:
            with self.lock:self.reason=self.reason or 'TAP_PROCESS_GROUP_UNRESOLVED'

    def ready(self):
        with self.lock:
            return (self.state=='READY' and self.stop is not None and not self.stop.is_set()
                and self.process is not None and self.process.poll() is None
                and self.graph_seen is not None and 0<=self.clock()-self.graph_seen<=.1)

    def snapshot(self):
        with self.lock:
            return dict(schema_version=1,state=self.state,reason_code=self.reason,source_session=self.source_session,
                tap_instance_id=self.instance,owned_process_exited=self.process is not None and self.process.poll() is not None,
                owned_group_gone=self.group_gone,cleanup_complete=self.done.is_set(),
                stopped_verified=None,motion_authorized=False,scope='one_read_only_velocity_metadata_process')
