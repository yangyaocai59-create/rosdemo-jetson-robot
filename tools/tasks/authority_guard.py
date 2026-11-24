"""Trusted optional Manager lifecycle binding for MotionAuthority.

Suppliers return trusted memory snapshots, never caller-provided readiness.
Even a stalled supplier is outside the short registration lock: cancellation
can revoke/mark preparation without waiting for it. No ROS/device startup.
"""
import copy
import threading
import time
import os
from framework.authority_protocol import AuthorityError, context, identifier, number


class ManagerAuthorityGuard:
    def __init__(self, authority, *, context_supplier, source_supplier,
                 output_supplier, handoff_supplier, clock=time.monotonic,health_channel_factory=None):
        self.authority = authority
        self.context_supplier = context_supplier
        self.source_supplier = source_supplier
        self.output_supplier = output_supplier
        self.handoff_supplier = handoff_supplier
        self.clock = clock
        self.lock = threading.RLock()
        self.receipt = None
        self.task_id = self.request_id = None
        self.expected_context = None
        self.preparing = None
        self.prepare_cancelled = False
        self.release_prepared = None
        self.health_channel_factory=health_channel_factory
        self.health_channel=None

    def _output(self):
        value = self.output_supplier()
        now = number(self.clock(), 'guard observation time')
        if (not isinstance(value, dict) or value.get('ready') is not True
            or value.get('authority_generation') != self.authority.generation
            or value.get('boot_id') != self.authority.boot_id):
            raise AuthorityError('FINAL_OUTPUT_BINDING_UNVERIFIED')
        stamp = number(value.get('received_monotonic_s'), 'guard observation time')
        identifier(value.get('publisher_endpoint'))
        if not 0 <= now-stamp <= .1:
            raise AuthorityError('FINAL_OUTPUT_BINDING_STALE')

    def prepare(self, task_id, payload, check):
        ticket = (task_id, payload['request_id'])
        with self.lock:
            if self.receipt is not None or self.preparing is not None:
                raise AuthorityError('AUTHORITY_PREVIOUS_TASK_UNRESOLVED')
            self.preparing, self.prepare_cancelled = ticket, False
        try:
            self._output()
            current = context(self.context_supplier())
            source = identifier(self.source_supplier())
            with self.lock:
                if self.preparing != ticket or self.prepare_cancelled:
                    raise AuthorityError('AUTHORITY_PREPARATION_CANCELLED')
                receipt = self.authority.reserve(task_id, current,
                    readiness_verified=check.get('ready') is True, source_session=source)
                self.expected_context = copy.deepcopy(current)
                self.receipt = receipt
                self.task_id, self.request_id = ticket
            if self.health_channel_factory is not None:
                channel=self.health_channel_factory(dict(receipt))
                with self.lock:
                    if (self.preparing!=ticket or self.prepare_cancelled or self.receipt!=receipt
                            or self.authority.snapshot()['state']!='RESERVED'):
                        channel.close()
                        raise AuthorityError('AUTHORITY_PREPARATION_CANCELLED')
                    self.health_channel=channel
            return self.snapshot()
        finally:
            with self.lock:
                if self.preparing == ticket:
                    self.preparing = None

    def before_permit(self, task_id):
        with self.lock:
            if task_id != self.task_id or self.receipt is None:
                raise AuthorityError('GUARD_TASK_MISMATCH')
            receipt, expected = dict(self.receipt), dict(self.expected_context)
        self._output()
        if context(self.context_supplier()) != expected:
            self.authority.revoke(task_id, reason='LOCALIZATION_EPOCH_CHANGED')
            raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')
        with self.lock:
            if self.receipt != receipt or self.task_id != task_id:
                raise AuthorityError('GUARD_TASK_MISMATCH')
            if self.authority.snapshot()['state'] != 'RESERVED':
                raise AuthorityError('AUTHORITY_NOT_RESERVED')
        # Allows initialization only: explicit health/quiescence activation is separate.
        return True

    def revoke(self, task_id):
        with self.lock:
            if self.preparing is not None and self.preparing[0] == task_id:
                self.prepare_cancelled = True
            matches = self.receipt is not None and task_id == self.task_id
            channel=self.health_channel if matches else None
        try:return self.authority.revoke(task_id) if matches else None
        finally:
            if channel is not None:channel.close()

    def child_context(self,task_id):
        """Manager owns the returned duplicate until its spawn finally block."""
        with self.lock:
            if task_id!=self.task_id:raise AuthorityError('GUARD_TASK_MISMATCH')
            channel=self.health_channel
            if channel is None:return {'env':{},'pass_fds':()}
            if not channel.valid:raise AuthorityError('EXECUTION_CHANNEL_INVALID')
            fd=os.dup(channel.child_descriptor)
            return {'env':{'ROSDEMO_EXECUTOR_HEALTH_FD':str(fd)},'pass_fds':(fd,)}

    def register_process(self,task_id,process):
        with self.lock:
            if task_id!=self.task_id:raise AuthorityError('GUARD_TASK_MISMATCH')
            channel=self.health_channel
        if channel is not None:channel.bind(process)

    def poll_execution_health(self,task_id):
        with self.lock:
            if task_id!=self.task_id or self.health_channel is None:
                raise AuthorityError('EXECUTION_CHANNEL_UNAVAILABLE')
            channel=self.health_channel
        return channel.poll()

    def acknowledge_activation(self,task_id):
        with self.lock:
            if task_id!=self.task_id or self.health_channel is None or self.receipt is None:
                raise AuthorityError('EXECUTION_CHANNEL_UNAVAILABLE')
            channel,receipt=self.health_channel,dict(self.receipt)
        channel.acknowledge_active(receipt,self.authority.snapshot())

    def cancel_preparation(self, request_id):
        with self.lock:
            if self.preparing is not None and self.preparing[1] == request_id:
                self.prepare_cancelled = True
            task_id = self.task_id if self.request_id == request_id else None
        return self.revoke(task_id) if task_id is not None else None

    def finish(self, task_id, result, *, group_gone, legacy_locks_free):
        with self.lock:
            if task_id != self.task_id or self.receipt is None:
                return False
            receipt = dict(self.receipt)
        if result.get('stopped_verified') is not True or group_gone is not True or legacy_locks_free is not True:
            return False
        self.authority.revoke(task_id, reason='EXECUTOR_FINISHED')
        snapshot = self.authority.snapshot()
        evidence = self.handoff_supplier(task_id, snapshot['drain_started'])
        if not isinstance(evidence, dict):
            return False
        with self.lock:
            if task_id != self.task_id or self.receipt != receipt:
                return False
            # This is only prepare: durable legacy release must happen before
            # the global authority becomes IDLE. Never open a second owner in
            # the old-record unlink/fsync uncertainty window.
            from framework.handoff import evaluate_handoff
            if evidence.get('handoff_requested_monotonic_s') != snapshot['drain_started']:
                return False
            checked = evaluate_handoff(task_id, evidence, self.authority.clock())
            if not checked['can_release']:
                return False
            self.release_prepared = (task_id, dict(receipt))
            return True

    def commit_release(self, task_id):
        with self.lock:
            if (self.release_prepared is None or self.release_prepared[0] != task_id
                or self.task_id != task_id or self.receipt != self.release_prepared[1]):
                return False
            receipt = dict(self.receipt)
        # Recollect after potentially slow durable IO; stale wheel evidence
        # must not be extended simply because its earlier check succeeded.
        snapshot = self.authority.snapshot()
        evidence = self.handoff_supplier(task_id, snapshot['drain_started'])
        if not isinstance(evidence, dict):
            return False
        with self.lock:
            if self.task_id != task_id or self.receipt != receipt:
                return False
            released = self.authority.finish_handoff(receipt, evidence=evidence)
            if not released['can_release']:
                return False
            self.receipt = None
            self.task_id = self.request_id = self.expected_context = None
            self.release_prepared = None
            if self.health_channel is not None:self.health_channel.close()
            self.health_channel=None
            return True

    def snapshot(self):
        with self.lock:
            task_id = self.task_id
        value = self.authority.snapshot()
        return dict(state=value['state'], reason_code=value['reason_code'], task_id=task_id,
                    authority_generation=value['authority_generation'], fence=value['fence'],
                    stopped_verified=None, lease_secret_exposed=False)
