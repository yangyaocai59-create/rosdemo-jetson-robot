"""Local, cooperative motion lease state machine; no ROS or device access.

Only trusted adapters supply readiness/handoff evidence. This is NOT a safety
certification or an authentication boundary against the same Unix user/root.
The preview adapter must not be mistaken for deployment to the real speed chain.
"""
import copy
import secrets
import threading
import time
from framework.authority_protocol import (AuthorityError, context, digest, exact,
                                           identifier, integer, number)


class MotionAuthority:
    def __init__(self, robot_id, boot_id, *, clock=time.monotonic,
                 ttl_s=.5, command_max_age_s=.2, health_max_age_s=.3,
                 deployment='isolated_software_only'):
        if deployment not in ('isolated_software_only','controlled_runtime_candidate'):
            raise ValueError('explicit supported authority deployment required')
        self.deployment=deployment
        self.robot_id = identifier(robot_id)
        self.boot_id = identifier(boot_id)
        self.generation = secrets.token_hex(16)
        self.clock = clock
        self.ttl = number(ttl_s, 'ttl', minimum=.01, maximum=2)
        self.command_age = number(command_max_age_s, 'command age', minimum=.001, maximum=1)
        self.health_age = number(health_max_age_s, 'health age', minimum=.001, maximum=1)
        self.lock = threading.RLock()
        self.state = 'BOOT_LOCKED'
        self.owner = None
        self.fence = 0
        self.revision = 0
        self.last_now = None
        self.command = None
        self.reason = 'STARTUP_RECONCILIATION_REQUIRED'
        self.drain_started = None

    def _now(self):
        try:
            now = number(self.clock(), 'monotonic')
        except (ValueError, TypeError):
            self._drain('MONOTONIC_CLOCK_INVALID', self.last_now or 0.)
            self.state = 'FAULT_LOCKED'
            raise AuthorityError('MONOTONIC_CLOCK_INVALID')
        if self.last_now is not None and now < self.last_now:
            self._drain('MONOTONIC_CLOCK_REGRESSED', self.last_now)
            self.state = 'FAULT_LOCKED'
            raise AuthorityError('MONOTONIC_CLOCK_REGRESSED')
        self.last_now = now
        if self.owner and self.state in ('RESERVED', 'ACTIVE') and now >= self.owner['deadline']:
            self._drain('LEASE_EXPIRED', now)
        if self.owner and self.state == 'ACTIVE':
            health_at = self.owner['health_at']
            if health_at is None or now-health_at > self.health_age:
                self._drain('HEALTH_STALE', now)
            elif self.command is not None and now-self.command['generated_monotonic_s'] > self.command_age:
                self._drain('COMMAND_STALE', now)
        return now

    def _drain(self, reason, now):
        if self.state not in ('DRAINING', 'FAULT_LOCKED'):
            self.drain_started = now
        self.state = 'DRAINING'
        self.reason = reason
        self.command = None
        self.revision += 1

    def reconcile_boot(self, *, no_unresolved_owners, output_isolated, stopped_verified):
        with self.lock:
            self._now()
            if self.state != 'BOOT_LOCKED' or not all(v is True for v in (no_unresolved_owners, output_isolated, stopped_verified)):
                raise AuthorityError('BOOT_RECONCILIATION_REQUIRED')
            self.state, self.reason = 'IDLE', None
            self.revision += 1

    def reserve(self, task_id, task_context, *, readiness_verified, source_session, source='navigation'):
        with self.lock:
            now = self._now()
            task_context = context(task_context)
            if self.state != 'IDLE':
                raise AuthorityError('AUTHORITY_BUSY')
            if task_context['robot_id'] != self.robot_id or task_context['boot_id'] != self.boot_id:
                raise AuthorityError('CONTEXT_IDENTITY_MISMATCH')
            if readiness_verified is not True or source not in ('navigation', 'teleop'):
                raise AuthorityError('READINESS_REQUIRED')
            self.fence += 1
            self.owner = dict(task_id=identifier(task_id), context=copy.deepcopy(task_context),
                              context_digest=digest(task_context), source=source,
                              source_session=identifier(source_session), lease_id=secrets.token_hex(24),
                              deadline=now+self.ttl, health_at=None, health_seq=-1,
                              renew_seq=-1, command_seq=-1, launch_receipt=None)
            self.state, self.reason, self.command = 'RESERVED', None, None
            self.revision += 1
            return self._receipt()

    def _receipt(self):
        return dict(authority_generation=self.generation, boot_id=self.boot_id,
                    lease_id=self.owner['lease_id'], fence=self.fence,
                    task_id=self.owner['task_id'], context_digest=self.owner['context_digest'],
                    source_session=self.owner['source_session'], deadline=self.owner['deadline'])

    def _owned(self, receipt):
        exact(receipt, ('authority_generation', 'boot_id', 'lease_id', 'fence', 'task_id',
                        'context_digest', 'source_session', 'deadline'))
        expected = self._receipt() if self.owner else None
        # Deadline is observational and changes on renewal; all other fields bind ownership.
        if expected is None or any(receipt[k] != expected[k] for k in expected if k != 'deadline') or type(receipt['fence']) is not int:
            raise AuthorityError('LEASE_IDENTITY_MISMATCH')
        if self.state not in ('RESERVED', 'ACTIVE'):
            raise AuthorityError('LEASE_NOT_ACTIVE')

    def health(self, receipt, sequence, *, ready, context_digest):
        with self.lock:
            now = self._now(); self._owned(receipt)
            try:
                integer(sequence, 'health sequence')
            except ValueError:
                self._drain('HEALTH_SEQUENCE_INVALID', now)
                raise AuthorityError('HEALTH_SEQUENCE_INVALID')
            if sequence <= self.owner['health_seq'] or ready is not True or context_digest != self.owner['context_digest']:
                self._drain('HEALTH_OR_CONTEXT_INVALID', now)
                raise AuthorityError('HEALTH_OR_CONTEXT_INVALID')
            self.owner.update(health_seq=sequence, health_at=now)
            self.revision += 1

    def activate(self, receipt, *, launch_receipt, producer_quiescent):
        with self.lock:
            now = self._now(); self._owned(receipt)
            if self.state != 'RESERVED' or producer_quiescent is not True:
                raise AuthorityError('PRODUCER_HANDOFF_REQUIRED')
            if self.owner['health_at'] is None or now-self.owner['health_at'] > self.health_age:
                raise AuthorityError('HEALTH_STALE')
            self.owner['launch_receipt'] = identifier(launch_receipt)
            self.state = 'ACTIVE'; self.revision += 1

    def renew(self, receipt, sequence, *, service_generation):
        with self.lock:
            now = self._now(); self._owned(receipt)
            try:
                integer(sequence, 'renew sequence')
            except ValueError:
                self._drain('RENEW_SEQUENCE_INVALID', now)
                raise AuthorityError('RENEW_SEQUENCE_INVALID')
            if (sequence <= self.owner['renew_seq'] or service_generation != self.owner['context']['service_generation']
                or self.owner['health_at'] is None or not 0 <= now-self.owner['health_at'] <= self.health_age):
                self._drain('RENEWAL_INVALID', now)
                raise AuthorityError('RENEWAL_INVALID')
            self.owner.update(renew_seq=sequence, deadline=now+self.ttl)
            self.revision += 1
            return self._receipt()

    def submit(self, receipt, sequence, *, source_session, generated_monotonic_s, linear, angular):
        with self.lock:
            now = self._now(); self._owned(receipt)
            try:
                integer(sequence, 'command sequence')
                number(generated_monotonic_s, 'generated time')
                number(linear, 'linear', minimum=-.15, maximum=.15)
                number(angular, 'angular', minimum=-.40, maximum=.40)
            except (ValueError, TypeError):
                self._drain('COMMAND_INVALID', now)
                raise AuthorityError('COMMAND_INVALID')
            if (self.state != 'ACTIVE' or source_session != self.owner['source_session']
                or sequence <= self.owner['command_seq']
                or not 0 <= now-generated_monotonic_s <= self.command_age):
                self._drain('COMMAND_SOURCE_OR_AGE_INVALID', now)
                raise AuthorityError('COMMAND_SOURCE_OR_AGE_INVALID')
            self.owner['command_seq'] = sequence
            self.command = dict(sequence=sequence, generated_monotonic_s=generated_monotonic_s,
                                linear=linear, angular=angular)
            self.revision += 1

    def revoke(self, task_id, *, reason='OPERATOR_CANCEL'):
        with self.lock:
            now = self._now(); identifier(task_id)
            if self.owner is None or self.owner['task_id'] != task_id:
                raise AuthorityError('TASK_IDENTITY_MISMATCH')
            if self.state not in ('DRAINING', 'FAULT_LOCKED'):
                self._drain(identifier(reason), now)
            return dict(revoke_acknowledged=True, stopped_verified=None, task_id=task_id)

    def invalidate_context(self, context_digest):
        with self.lock:
            now = self._now()
            if self.owner and self.owner['context_digest'] == context_digest:
                self._drain('LOCALIZATION_EPOCH_CHANGED', now)

    def finish_handoff(self, receipt, *, evidence):
        with self.lock:
            now = self._now()
            if self.owner is None or self.state != 'DRAINING':
                raise AuthorityError('NO_DRAINING_OWNER')
            expected = self._receipt()
            if any(receipt.get(k) != expected[k] for k in expected if k != 'deadline'):
                raise AuthorityError('LEASE_IDENTITY_MISMATCH')
            from framework.handoff import evaluate_handoff
            if evidence.get('handoff_requested_monotonic_s') != self.drain_started:
                raise AuthorityError('HANDOFF_TIME_MISMATCH')
            result = evaluate_handoff(self.owner['task_id'], evidence, now)
            if not result['can_release']:
                return result
            self.owner = self.command = None
            self.state, self.reason = 'IDLE', None
            self.revision += 1
            return result

    def snapshot(self):
        with self.lock:
            now = self._now()
            if self.state == 'ACTIVE':
                if self.owner['health_at'] is None or now-self.owner['health_at'] > self.health_age:
                    self._drain('HEALTH_STALE', now)
                elif self.command is not None and now-self.command['generated_monotonic_s'] > self.command_age:
                    self._drain('COMMAND_STALE', now)
            return dict(schema_version=1, authority_generation=self.generation, boot_id=self.boot_id,
                        robot_id=self.robot_id, revision=self.revision, state=self.state,
                        reason_code=self.reason, fence=self.fence, sampled_monotonic_s=now,
                        deadline=self.owner['deadline'] if self.owner else None,
                        context_digest=self.owner['context_digest'] if self.owner else None,
                        source_session=self.owner['source_session'] if self.owner else None,
                        drain_started=self.drain_started, command=copy.deepcopy(self.command),
                        stopped_verified=None, deployment=self.deployment)


class FinalLeaseGate:
    """Consumes authority snapshots without extending their deadlines or command age."""
    def __init__(self, *, authority_generation, boot_id, clock=time.monotonic,
                 snapshot_max_age_s=.1, command_max_age_s=.2):
        self.generation = identifier(authority_generation)
        self.boot_id = identifier(boot_id)
        self.clock = clock
        self.max_age = number(snapshot_max_age_s, 'snapshot age', minimum=.001, maximum=1)
        self.command_age = number(command_max_age_s, 'command age', minimum=.001, maximum=1)
        self.revision = -1
        self.last_now = None
        self.value = None
        self.invalidated = False

    def receive(self, snapshot):
        try:
            value = copy.deepcopy(snapshot)
            now = number(self.clock(), 'now')
            if (not isinstance(value, dict) or type(value.get('schema_version')) is not int
                or value['schema_version'] != 1 or type(value.get('revision')) is not int
                or value.get('authority_generation') != self.generation or value.get('boot_id') != self.boot_id
                or value['revision'] < self.revision or self.invalidated):
                raise ValueError('guard identity')
            number(value.get('sampled_monotonic_s'), 'sampled time')
            if not 0 <= now-value['sampled_monotonic_s'] <= self.max_age:
                raise ValueError('stale snapshot')
            if value.get('state') not in ('BOOT_LOCKED', 'IDLE', 'RESERVED', 'ACTIVE', 'DRAINING', 'FAULT_LOCKED'):
                raise ValueError('unknown guard state')
            if value['state'] == 'ACTIVE':
                number(value.get('deadline'), 'deadline')
                if value['deadline'] <= now: raise ValueError('expired snapshot')
                if value.get('command') is not None:
                    cmd = value['command']
                    exact(cmd, ('sequence', 'generated_monotonic_s', 'linear', 'angular'))
                    integer(cmd['sequence'], 'command sequence')
                    number(cmd['generated_monotonic_s'], 'command time')
                    number(cmd['linear'], 'linear', minimum=-.15, maximum=.15)
                    number(cmd['angular'], 'angular', minimum=-.4, maximum=.4)
            self.revision, self.value = value['revision'], value
        except (ValueError, TypeError, KeyError):
            self.invalidated = True; self.value = None
            raise AuthorityError('GUARD_IDENTITY_INVALID')

    def tick(self):
        try:
            now = number(self.clock(), 'now')
        except (ValueError, TypeError):
            self.invalidated = True
            return 0., 0.
        if self.last_now is not None and now < self.last_now:
            self.invalidated = True
        self.last_now = now
        v = self.value
        if self.invalidated or v is None or v['state'] != 'ACTIVE':
            return 0., 0.
        if not 0 <= now-v['sampled_monotonic_s'] <= self.max_age or now >= v['deadline']:
            self.invalidated = True
            return 0., 0.
        cmd = v.get('command')
        if cmd is None:
            return 0., 0.
        if not 0 <= now-cmd['generated_monotonic_s'] <= self.command_age:
            self.invalidated = True
            return 0., 0.
        return cmd['linear'], cmd['angular']
