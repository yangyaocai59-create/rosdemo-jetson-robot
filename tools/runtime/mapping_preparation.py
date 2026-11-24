"""Single owned zero-only mapping preparation attempt, no task or motion API.

Trusted deployment injects a spawn-only port and a bounded read-only probe.
This owner must not be used to launch a second full robot stack. A failed or
cancelled attempt keeps its original child until explicit zero-checked cleanup.
No CLI or web endpoint constructs this class automatically.
"""
import copy
from contextlib import contextmanager
import secrets
import threading
import time

from framework.authority_protocol import AuthorityError,identifier,number
from framework.mapping_bootstrap import zero_evidence
from tasks.mapping_process import finish_mapping_child


class MappingPreparationOwner:
    def __init__(self,*,boot_id,spawn_paused,ready_probe,zero_supplier,invalidate_context,
                 finish=finish_mapping_child,clock=time.monotonic,timeout_s=25.):
        for port in (spawn_paused,ready_probe,zero_supplier,invalidate_context,finish):
            if not callable(port):raise ValueError('trusted owned preparation ports required')
        self.boot_id=identifier(boot_id);self.spawn=spawn_paused;self.probe=ready_probe
        self.zero=zero_supplier;self.finish=finish;self.clock=clock
        self.invalidate=invalidate_context
        self.timeout=number(timeout_s,'mapping preparation timeout',minimum=.01,maximum=60)
        self.lock=threading.RLock();self.cancel_event=threading.Event()
        self.state='EMPTY';self.ticket=None;self.process=None;self.session=None
        self.started=None;self.real_started=None;self.last_now=None;self.reason=None
        self.receipt=None;self.cleanup=None;self.running=None;self.working=False
        self.generation=None
        self.spawn_attempted=False;self.spawn_returned=False

    def _now(self):
        now=number(self.clock(),'mapping preparation time')
        with self.lock:
            if self.last_now is not None and now<self.last_now:raise AuthorityError('MAPPING_PREPARATION_CLOCK_REGRESSED')
            self.last_now=now
        return now

    def _check(self):
        now=self._now()
        if self.cancel_event.is_set():raise AuthorityError('MAPPING_PREPARATION_CANCELLED')
        if now-self.started>=self.timeout or time.monotonic()-self.real_started>=self.timeout:
            raise AuthorityError('MAPPING_PREPARATION_TIMEOUT')
        return now

    def _zero(self):
        facts=self.zero(copy.deepcopy(self.ticket))
        value=zero_evidence(facts,self.ticket,self.boot_id,self._now())
        if self.generation is None:self.generation=value['authority_generation']
        elif value['authority_generation']!=self.generation:raise AuthorityError('MAPPING_ZERO_AUTHORITY_CHANGED')
        return value

    def _alive(self):
        # This is the sole reaper. status() never polls a process being cleaned.
        with self.lock:
            self.running=self.process is not None and self.process.poll() is None
            if not self.running:raise AuthorityError('MAPPING_PREPARATION_CHILD_EXITED')

    def reserve(self,ticket):
        """Register an attempt before input checks; never spawn or probe."""
        if (not isinstance(ticket,dict) or set(ticket)!={'change_id','epoch_seq','operation'}
                or ticket['operation']!='initialize_mapping' or type(ticket['epoch_seq']) is not int
                or ticket['epoch_seq']<1):raise ValueError('new mapping change ticket required')
        identifier(ticket['change_id'])
        with self.lock:
            if self.state=='RESERVED' and ticket==self.ticket:
                if self.cancel_event.is_set():raise AuthorityError('MAPPING_PREPARATION_CANCELLED')
                return True
            if self.state!='EMPTY':
                if ticket!=self.ticket:raise AuthorityError('MAPPING_PREPARATION_OWNER_OCCUPIED')
                # The coordinator supplies idempotent request replay. Do not
                # turn an old PREPARED receipt into a fresh start acknowledgement.
                raise AuthorityError('MAPPING_PREPARATION_ALREADY_ATTEMPTED')
            if self.cancel_event.is_set():raise AuthorityError('MAPPING_PREPARATION_CANCELLED')
            self.ticket=copy.deepcopy(ticket);self.session=secrets.token_hex(16)
            self.state='RESERVED'
            return True

    def prepare(self,ticket):
        self.reserve(ticket)
        with self.lock:
            if self.state!='RESERVED' or self.ticket!=ticket:
                raise AuthorityError('MAPPING_PREPARATION_OWNER_OCCUPIED')
            if self.cancel_event.is_set():raise AuthorityError('MAPPING_PREPARATION_CANCELLED')
            self.state='CHECKING_ZERO';self.working=True
        try:
            self.started=self._now();self.real_started=time.monotonic()
            self._zero();self._check()
            with self.lock:
                self._check();self.state='SPAWNING';self.spawn_attempted=True
            # Registration precedes the external spawn call. Cancellation can
            # mark it pending without waiting for the spawn port to return.
            # A late returned handle is ALWAYS retained before checking cancel.
            process=self.spawn(self.session)
            with self.lock:self.process=process;self.spawn_returned=True;self.state='WAITING_READY'
            if type(getattr(process,'pid',None)) is not int or process.pid<=1:
                raise AuthorityError('MAPPING_PREPARATION_PROCESS_INVALID')
            self._check();self._alive()
            while True:
                self._check();self._alive()
                ready=self.probe(self.session,process.pid)
                self._check();self._alive()
                if ready is not True:
                    if ready is not False:raise ValueError('strict readiness boolean required')
                    self.cancel_event.wait(.02);continue
                self._zero();self._check();self._alive()
                with self.lock:
                    self._check()
                    self.receipt=dict(schema_version=1,change_id=ticket['change_id'],boot_id=self.boot_id,
                        session_id=self.session,started_monotonic_s=self.started,zero_only=True)
                    self.state='PREPARED'
                    return copy.deepcopy(self.receipt)
        except BaseException as exc:
            with self.lock:
                self.state='FAULT';self.reason=getattr(exc,'code','MAPPING_PREPARATION_FAILED')
            raise
        finally:
            with self.lock:self.working=False

    @contextmanager
    def confirmation(self,startup):
        """Serialize a short in-memory context commit with cancel/cleanup.

        The caller collects ROS observations BEFORE entering this scope. Do not
        perform IO or acquire Runtime's locks inside it. This is a point-in-time
        liveness check, not a replacement for ongoing graph/output supervision.
        """
        with self.lock:
            if self.cancel_event.is_set():raise AuthorityError('MAPPING_PREPARATION_CANCELLED')
            if self.state!='PREPARED':raise AuthorityError('MAPPING_PREPARATION_NOT_PREPARED')
            if startup!=self.receipt:raise AuthorityError('MAPPING_PREPARATION_RECEIPT_MISMATCH')
            try:
                self._now();self._alive()
            except BaseException as exc:
                self.state='FAULT';self.reason=getattr(exc,'code','MAPPING_PREPARATION_FAILED')
                raise
            yield

    def cancel(self):
        # Register immediately, including while a short context commit holds
        # the lock. Never claim that cancellation has stopped the child.
        self.cancel_event.set()
        with self.lock:
            invalidate=self.receipt is not None and self.state not in ('CLOSED','CLEANING')
            if invalidate:self.state='CANCELLED'
            ticket=copy.deepcopy(self.ticket)
        # Outside the owner lock: invalidation may revoke an authority. It must
        # complete before cancellation is acknowledged for a prepared session.
        if invalidate:
            try:
                if self.invalidate(ticket) is not True:
                    raise AuthorityError('MAPPING_CONTEXT_INVALIDATION_UNCONFIRMED')
            except BaseException as exc:
                with self.lock:
                    self.state='FAULT';self.reason=getattr(exc,'code','MAPPING_CONTEXT_INVALIDATION_FAILED')
                raise
        return self.snapshot()

    def close(self):
        with self.lock:
            if self.working or self.state=='CLEANING':raise AuthorityError('MAPPING_PREPARATION_STILL_WORKING')
            if self.state=='CLOSED':return copy.deepcopy(self.cleanup)
            if self.spawn_attempted and (not self.spawn_returned or type(getattr(self.process,'pid',None)) is not int
                                         or self.process.pid<=1):
                raise AuthorityError('MAPPING_PREPARATION_SPAWN_UNCERTAIN')
            self.cancel_event.set();self.state='CLEANING';process=self.process
        try:
            # Verify output and producer/wheels BEFORE stopping the component.
            # No-child failures may still have uncertain side effects in an
            # invalid spawn port; EMPTY is the only provably no-attempt state.
            if self.ticket is not None:
                if self.invalidate(copy.deepcopy(self.ticket)) is not True:
                    raise AuthorityError('MAPPING_CONTEXT_INVALIDATION_UNCONFIRMED')
                self._zero()
            result=self.finish(process)
            with self.lock:self.cleanup=copy.deepcopy(result)
            expected_created=process is not None
            if (not isinstance(result,dict) or result.get('created') is not expected_created
                    or result.get('cleanup_verified') is not True
                    or expected_created and (result.get('leader_exited') is not True
                                             or result.get('process_group_gone') is not True)):
                raise AuthorityError('MAPPING_PREPARATION_CLEANUP_UNCONFIRMED')
            with self.lock:self.cleanup=copy.deepcopy(result);self.state='CLOSED';self.running=False
            return copy.deepcopy(result)
        except BaseException as exc:
            with self.lock:self.state='FAULT';self.reason=getattr(exc,'code','MAPPING_PREPARATION_CLEANUP_FAILED')
            raise

    def snapshot(self):
        with self.lock:
            return dict(state=self.state,session_id=self.session,
                boot_id=self.boot_id,ticket=copy.deepcopy(self.ticket),
                change_id=self.ticket['change_id'] if self.ticket else None,
                registered_process_id=getattr(self.process,'pid',None),
                last_observed_running=self.running,working=self.working,
                cancellation_requested=self.cancel_event.is_set(),reason_code=self.reason,
                spawn_attempted=self.spawn_attempted,spawn_returned=self.spawn_returned,
                unresolved=self.state not in ('EMPTY','CLOSED'),cleanup=copy.deepcopy(self.cleanup),
                motion_submitted=False)
