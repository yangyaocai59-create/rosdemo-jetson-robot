"""One controlled localization operation, explicit later alignment confirmation.

This is an injected adapter used by the same runtime authority, not a second
task manager. Native service acknowledgement never implies READY or load proof.
The native callback must be bounded and serviced by a separate ROS executor.
"""
import copy
import secrets
import threading
import time
from framework.authority_protocol import AuthorityError, digest, identifier, json_copy, number
from framework.mapping_bootstrap import zero_evidence,startup_receipt

OPERATIONS = {'initial_pose': 'initial_pose', 'load_map': 'load_map',
              'reset': 'reset', 'pause_measurements': 'mode_change'}


class LocalizationChangeCoordinator:
    def __init__(self, context, *, stop_evidence, apply_native, clock=time.monotonic,
                 stop_timeout_s=10., capacity=128,mode='localization',
                 prepare_mapping=None,observe_mapping=None,mapping_confirmation=None,mapping_admission=None,
                 reserve_mapping=None,finish_mapping=None,mapping_start_timeout_s=30.):
        if mode not in ('localization','mapping'):raise ValueError('supported localization context mode required')
        self.mode=mode
        if type(capacity) is not int or not 1 <= capacity <= 1024:
            raise ValueError('invalid change capacity')
        self.context, self.stop_evidence, self.apply_native = context, stop_evidence, apply_native
        self.clock = clock
        self.stop_timeout = number(stop_timeout_s, 'stop timeout', minimum=.01, maximum=30)
        mapping_ports=(prepare_mapping,observe_mapping,mapping_confirmation,mapping_admission,reserve_mapping)
        if any(port is not None for port in mapping_ports) and not all(callable(port) for port in mapping_ports):
            raise ValueError('trusted mapping preparation/observation/confirmation/admission/reservation ports required')
        self.prepare_mapping,self.observe_mapping=prepare_mapping,observe_mapping
        self.mapping_confirmation=mapping_confirmation
        self.mapping_admission=mapping_admission
        self.reserve_mapping=reserve_mapping
        if finish_mapping is not None and (not callable(finish_mapping) or prepare_mapping is None):
            raise ValueError('trusted mapping retirement port requires mapping preparation')
        self.finish_mapping=finish_mapping
        self.mapping_start_timeout=number(mapping_start_timeout_s,'mapping startup timeout',minimum=.01,maximum=60)
        self.capacity = capacity
        self.lock = threading.RLock()
        self.calls = {}
        self.active = None
        self.closed = threading.Event()

    def execute(self, operation, payload, *, request_id=None):
        if operation not in OPERATIONS:
            raise ValueError('unsupported native operation')
        return self._execute(operation,payload,request_id=request_id)

    def initialize_mapping(self,*,request_id):
        """Runtime-only zero preparation; not exposed by native ROS ingress.

        The injected owner starts its own paused mapping stack and retains all
        process handles even on error. No goal, lease or velocity is issued.
        A repeated request observes the original attempt, never starts again.
        """
        identifier(request_id)
        if self.mode!='mapping' or self.prepare_mapping is None:
            raise AuthorityError('MAPPING_ZERO_PREPARATION_UNAVAILABLE')
        return self._execute('initialize_mapping',{},request_id=request_id)

    def _execute(self,operation,payload,*,request_id):
        fresh_mapping=operation=='initialize_mapping'
        frozen = json_copy(payload)
        if not isinstance(frozen, dict): raise ValueError('typed change payload required')
        request_id = identifier(request_id or secrets.token_hex(16))
        fingerprint = digest({'operation': operation, 'payload': frozen})
        with self.lock:
            if self.closed.is_set(): raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
            if request_id in self.calls:
                old = self.calls[request_id]
                if old['fingerprint'] != fingerprint:
                    raise AuthorityError('LOCALIZATION_REQUEST_CONFLICT')
                return self._public(old)
            if self.active is not None:
                raise AuthorityError('LOCALIZATION_CHANGE_BUSY')
            if any(item['operation']=='initialize_mapping' and item['state']!='RETIRED'
                   for item in self.calls.values()):
                raise AuthorityError('MAPPING_PREVIOUS_SESSION_NOT_RETIRED')
            if len(self.calls) >= self.capacity:
                raise AuthorityError('LOCALIZATION_CHANGE_CAPACITY')
            if fresh_mapping and self.mapping_admission() is not True:
                raise AuthorityError('MAPPING_FRESH_OWNER_REQUIRED')
            row = dict(request_id=request_id, fingerprint=fingerprint, operation=operation,
                       state='INVALIDATING', ticket=None, native_ack=None, reason_code=None)
            self.calls[request_id] = row
            self.active = request_id
        ticket = None
        try:
            # begin_change invalidates E1 BEFORE its revoke callback and before
            # the stop collector or any native ROS request can execute.
            ticket = self.context.begin_change('initialize_mapping' if fresh_mapping else OPERATIONS[operation])
            with self.lock:
                row.update(ticket=copy.deepcopy(ticket), state='WAITING_STOP')
            if fresh_mapping:
                if self.reserve_mapping(copy.deepcopy(ticket)) is not True:
                    raise AuthorityError('MAPPING_RESERVATION_UNCONFIRMED')
                with self.lock:row['preparation_reserved']=True
            started = number(self.clock(), 'change monotonic')
            real_started = time.monotonic()
            last = started
            while True:
                if self.closed.is_set(): raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
                now = number(self.clock(), 'change monotonic')
                if now < last: raise AuthorityError('LOCALIZATION_CLOCK_REGRESSED')
                if now-started >= self.stop_timeout or time.monotonic()-real_started >= self.stop_timeout:
                    raise AuthorityError('LOCALIZATION_STOP_TIMEOUT')
                facts = self.stop_evidence(copy.deepcopy(ticket))
                # A slow collector may return true after consuming the entire
                # deadline. Re-read clocks/close state before any native change;
                # do not convert that old result into permission to forward.
                completed = number(self.clock(), 'stop collection completion')
                if completed < now:raise AuthorityError('LOCALIZATION_CLOCK_REGRESSED')
                if completed-started >= self.stop_timeout or time.monotonic()-real_started >= self.stop_timeout:
                    raise AuthorityError('LOCALIZATION_STOP_TIMEOUT')
                if self.closed.is_set():raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
                if (isinstance(facts, dict) and facts.get('stopped_verified') is True
                        and facts.get('producer_quiescent') is True):
                    if fresh_mapping:
                        zero=zero_evidence(facts,ticket,self.context.boot_id,completed)
                        row['zero_authority_generation']=zero['authority_generation']
                    break
                last = completed
                time.sleep(.01)
            # The trusted stop collector is responsible for freshness, exact
            # task/lease identities and the independent wheel-stop window.
            mapping_window={}
            stop_completed=completed
            def apply_once():
                if self.closed.is_set(): raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
                if fresh_mapping:
                    # Native startup can block; late success stays unknown and
                    # cannot be promoted to a usable context or silently retried.
                    launch_started=number(self.clock(),'mapping launch start')
                    if launch_started<stop_completed:raise AuthorityError('MAPPING_ZERO_STARTUP_TIMEOUT_OR_CLOCK')
                    real_launch_started=time.monotonic()
                    mapping_window.update(started=launch_started,real_started=real_launch_started)
                    result=self.prepare_mapping(copy.deepcopy(ticket))
                    completed=number(self.clock(),'mapping launch completion')
                    if (not launch_started<=completed<launch_started+self.mapping_start_timeout
                            or time.monotonic()-real_launch_started>=self.mapping_start_timeout):
                        raise AuthorityError('MAPPING_ZERO_STARTUP_TIMEOUT_OR_CLOCK')
                    return startup_receipt(result,ticket,self.context.boot_id,launch_started,completed)
                return self.apply_native(operation, copy.deepcopy(frozen))
            receipt = self.context.apply(ticket, stopped_verified=True, producer_quiescent=True,
                operation=apply_once)
            if self.closed.is_set(): raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
            if fresh_mapping:
                after=self.stop_evidence(copy.deepcopy(ticket))
                checked=number(self.clock(),'post mapping zero check')
                if (not receipt['started_monotonic_s']<=checked<mapping_window['started']+self.mapping_start_timeout
                        or time.monotonic()-mapping_window['real_started']>=self.mapping_start_timeout):
                    raise AuthorityError('MAPPING_ZERO_STARTUP_TIMEOUT_OR_CLOCK')
                zero=zero_evidence(after,ticket,self.context.boot_id,checked)
                if zero['authority_generation']!=row['zero_authority_generation']:
                    raise AuthorityError('MAPPING_ZERO_AUTHORITY_CHANGED')
                if self.closed.is_set():raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
            with self.lock:
                row.update(state='VERIFYING', native_ack=receipt)
            return self._public(row)
        except BaseException as exc:
            reason = exc.code if isinstance(exc, AuthorityError) else 'LOCALIZATION_CHANGE_FAILED'
            if ticket is not None:
                self.context.fail(ticket, reason)
            with self.lock:
                row.update(state='FAULT', reason_code=reason)
            raise

    def confirm_mapping(self,request_id,change_id,*,alignment_confirmed):
        """Trusted observer supplies pose/map/TF; caller supplies no coordinates.

        Human alignment confirmation does not replace the independently read
        zero-output, wheel, source-age and session identity facts.
        """
        with self.lock:
            if self.closed.is_set():raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
            row=self.calls.get(request_id)
            if (row is None or row['operation']!='initialize_mapping' or row['state']!='VERIFYING'
                    or self.active!=request_id or row['ticket']['change_id']!=change_id):
                raise AuthorityError('LOCALIZATION_CONFIRMATION_MISMATCH')
            if alignment_confirmed is not True:raise AuthorityError('MAPPING_INITIALIZATION_CONFIRMATION_REQUIRED')
            ticket=copy.deepcopy(row['ticket']);startup=copy.deepcopy(row['native_ack'])
        # Collector IO must not block status/close/cancellation registration.
        observation=self.observe_mapping(copy.deepcopy(startup))
        with self.lock:
            if self.closed.is_set():raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
            if row['state']!='VERIFYING' or self.active!=request_id:
                raise AuthorityError('LOCALIZATION_CONFIRMATION_MISMATCH')
            try:
                # Commit under the ORIGINAL process owner's guard. ROS data
                # collection above remains outside the guard, so cancellation
                # during collection is not delayed by a slow observer.
                with self.mapping_confirmation(copy.deepcopy(startup)):
                    if self.closed.is_set():raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
                    now=number(self.clock(),'mapping verification completion')
                    value=self.context.verify_mapping(ticket,startup=startup,observation=observation,
                        authority_generation=row['zero_authority_generation'],now=now,
                        alignment_confirmed=alignment_confirmed)
            except (AuthorityError,ValueError,TypeError,KeyError):
                # Contradictory or stale evidence never auto-recovers the same
                # initialization. Runtime owner must retain its resources.
                self.context.fail(ticket,'MAPPING_INITIALIZATION_EVIDENCE_UNVERIFIED')
                row.update(state='FAULT',reason_code='MAPPING_INITIALIZATION_EVIDENCE_UNVERIFIED')
                raise
            row.update(state='READY',context=value)
            self.active=None
            return self._public(row)

    def retire_mapping(self,request_id,change_id):
        """Close an owned session; safe cleanup is also allowed after close()."""
        if self.finish_mapping is None:raise AuthorityError('MAPPING_RETIREMENT_UNAVAILABLE')
        with self.lock:
            row=self.calls.get(request_id)
            if (row is None or row['operation']!='initialize_mapping' or row['ticket'] is None
                    or row['ticket']['change_id']!=change_id):
                raise AuthorityError('MAPPING_RETIREMENT_IDENTITY_MISMATCH')
            if row['state']=='RETIRED':return self._public(row)
            if row['state'] not in ('VERIFYING','READY','FAULT') or self.active not in (None,request_id):
                raise AuthorityError('MAPPING_RETIREMENT_BUSY')
            ticket=copy.deepcopy(row['ticket'])
            row.setdefault('pre_retirement_state',row['state'])
            row.setdefault('pre_retirement_reason_code',row['reason_code'])
            row['retirement_attempts']=row.get('retirement_attempts',0)+1
            self.active=request_id;row.update(state='RETIRING')
        try:
            receipt=self.finish_mapping(ticket,lambda facts:self.context.retire_mapping(ticket,facts))
            with self.lock:
                row.update(state='RETIRED',cleanup=receipt,reason_code=None)
                self.active=None
                return self._public(row)
        except BaseException as exc:
            with self.lock:
                reason=getattr(exc,'code','MAPPING_RETIREMENT_FAILED')
                row.setdefault('first_retirement_failure',reason)
                row.update(state='FAULT',reason_code=reason)
            raise

    def confirm(self, request_id, change_id, *, map_bundle_digest, publisher_session,
                tf_fresh, alignment_confirmed):
        with self.lock:
            if self.closed.is_set(): raise AuthorityError('LOCALIZATION_GATEWAY_CLOSED')
            row = self.calls.get(request_id)
            if (row is None or row['state'] != 'VERIFYING' or self.active != request_id
                    or row['ticket']['change_id'] != change_id):
                raise AuthorityError('LOCALIZATION_CONFIRMATION_MISMATCH')
            # No native Pose topic/Empty service offers memory-generation proof.
            context = self.context.verify(row['ticket'], map_bundle_digest=map_bundle_digest,
                publisher_session=publisher_session, tf_fresh=tf_fresh,
                alignment_confirmed=alignment_confirmed, load_ack_verified=False,mode=self.mode)
            row.update(state='READY', context=context)
            self.active = None
            return self._public(row)

    def status(self, request_id):
        with self.lock:
            if request_id not in self.calls: raise AuthorityError('LOCALIZATION_REQUEST_UNKNOWN')
            return self._public(self.calls[request_id])

    def _public(self, row):
        with self.lock:
            return copy.deepcopy({key: value for key, value in row.items()
                                  if key != 'fingerprint'})

    def close(self):
        # Does not assert a native request was cancelled or applied.
        self.closed.set()
