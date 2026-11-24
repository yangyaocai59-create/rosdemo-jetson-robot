"""Coherent software integration of W1-W3/W5, supplied trusted adapters only.

No second TaskManager and no device startup. Startup, actual stop collection and
producer isolation are explicit external responsibilities, never inferred here.
"""
import threading
from framework.authority_protocol import AuthorityError, digest, identifier
from framework.motion_authority import MotionAuthority, FinalLeaseGate
from framework.localization_epoch import LocalizationContextAuthority
from framework.readiness_receipt import ReadinessReceipts
from skills.runner import SkillRunner


class FoundationSession:
    def __init__(self, *, robot_id, boot_id, service_generation, release_id,
                 policy_digest, clock, skill_adapters):
        self.robot_id, self.boot_id = identifier(robot_id), identifier(boot_id)
        self.service_generation = identifier(service_generation)
        self.release_id, self.policy_digest = identifier(release_id), identifier(policy_digest)
        self.clock = clock
        self.authority = MotionAuthority(robot_id, boot_id, clock=clock)
        self.context = LocalizationContextAuthority(boot_id, revoke=self._invalidate)
        self.confirmations = ReadinessReceipts(service_generation, clock=clock)
        self.gate = FinalLeaseGate(authority_generation=self.authority.generation, boot_id=boot_id, clock=clock)
        self.lock = threading.RLock()
        self.task_id = None
        self.request_id = None
        self.admissions = {}
        self.lease = None
        self.runner = SkillRunner(skill_adapters, check_context=self.context.require,
                                  authorize_motion=self._authorize, clock=clock)

    def _invalidate(self, previous):
        # Localization state is already invalid before this callback runs.
        with self.lock:
            task_id = self.task_id
        if task_id is not None:
            self.authority.revoke(task_id, reason='LOCALIZATION_EPOCH_CHANGED')
            self._cancel_skill(task_id)
        self.gate.receive(self.authority.snapshot())

    def binding(self, *, task_kind, target, bounds):
        value = self.context.current()
        if value['state'] != 'READY': raise AuthorityError('LOCALIZATION_NOT_READY')
        return dict(robot_id=self.robot_id, boot_id=self.boot_id,
                    service_generation=self.service_generation, release_id=self.release_id,
                    policy_digest=self.policy_digest, localization_context=value['context'],
                    task_kind=task_kind, target=target, bounds=bounds)

    def prepare(self, binding, *, ready):
        self._check_binding(binding)
        return self.confirmations.issue(binding, ready=ready)

    def _check_binding(self, binding):
        if (binding.get('robot_id') != self.robot_id or binding.get('boot_id') != self.boot_id
            or binding.get('service_generation') != self.service_generation
            or binding.get('release_id') != self.release_id or binding.get('policy_digest') != self.policy_digest):
            raise AuthorityError('PREPARATION_IDENTITY_CHANGED')
        if binding.get('localization_context') != self.context.require(binding['localization_context']['context_id']):
            raise AuthorityError('LOCALIZATION_EPOCH_CHANGED')

    def reserve(self, task_id, request_id, receipt_id, binding, *, source_session):
        with self.lock:
            if request_id in self.admissions:
                previous = self.admissions[request_id]
                if (previous['task_id'] != task_id or previous['receipt_id'] != receipt_id
                    or previous['binding_digest'] != digest(binding)):
                    raise AuthorityError('REQUEST_PAYLOAD_CONFLICT')
                # Replay returns the original admission; even a completed one
                # can never allocate another lease under the same request ID.
                return dict(previous['lease'])
            self._check_binding(binding)
            consumed = self.confirmations.consume(request_id, receipt_id, binding)
            if self.task_id is not None:
                if self.task_id == task_id and self.lease is not None and self.request_id == request_id:
                    return dict(self.lease)
                raise AuthorityError('SESSION_TASK_UNRESOLVED')
            ctx = dict(robot_id=self.robot_id, boot_id=self.boot_id,
                       service_generation=self.service_generation,
                       localization_epoch=binding['localization_context']['context_id'],
                       release_id=self.release_id, policy_digest=self.policy_digest)
            self.lease = self.authority.reserve(task_id, ctx, readiness_verified=True,
                                                source_session=source_session)
            self.task_id = task_id
            self.request_id = request_id
            self.admissions[request_id] = dict(task_id=task_id, receipt_id=receipt_id,
                binding_digest=digest(binding), lease=dict(self.lease), state='RESERVED')
            return dict(self.lease)

    def activate(self, receipt, *, launch_receipt, producer_quiescent, ready):
        with self.lock:
            if self.lease is None or receipt != self.lease:
                raise AuthorityError('SESSION_NO_MATCHING_OWNER')
            self.context.require(self.authority.owner['context']['localization_epoch'])
            self.authority.health(self.lease, 0, ready=ready, context_digest=self.lease['context_digest'])
            self.authority.activate(self.lease, launch_receipt=launch_receipt,
                                    producer_quiescent=producer_quiescent)
            self.admissions[self.request_id]['state'] = 'ACTIVE'

    def _authorize(self, request):
        with self.lock:
            snap = self.authority.snapshot()
            return (request.task_id == self.task_id and snap['state'] == 'ACTIVE'
                    and request.policy_digest == self.policy_digest
                    and self.authority.owner['context']['localization_epoch'] == request.context_ref)

    def cancel(self, task_id, *, interrupt):
        # No storage or broad Manager lock is acquired by this stop request.
        with self.lock:
            if self.task_id != task_id:
                raise AuthorityError('TASK_IDENTITY_MISMATCH')
        errors = []
        try: ack = self.authority.revoke(task_id)
        except Exception as exc:
            errors.append(type(exc).__name__); ack = {'revoke_acknowledged': False, 'stopped_verified': None}
        self._cancel_skill(task_id)
        try: interrupt(task_id)
        except Exception as exc: errors.append(type(exc).__name__)
        return dict(ack, errors=errors)

    def _cancel_skill(self, task_id):
        with self.runner.lock:
            active = self.runner.active
        if active is not None and active[0] == task_id:
            self.runner.cancel(*active)

    def preview_output(self):
        self.gate.receive(self.authority.snapshot())
        return self.gate.tick()

    def finish_handoff(self, task_id, *, evidence):
        with self.lock:
            if task_id != self.task_id or self.lease is None:
                raise AuthorityError('TASK_IDENTITY_MISMATCH')
            if self.runner.active is not None:
                raise AuthorityError('SKILL_CLEANUP_UNVERIFIED')
            result = self.authority.finish_handoff(self.lease, evidence=evidence)
            if result['can_release']:
                self.admissions[self.request_id]['state'] = 'TERMINAL'
                self.task_id = self.request_id = self.lease = None
                # Explicit proven handoff, not a fresh heartbeat, rearms a new
                # local gate after a previous timeout/revocation.
                self.gate = FinalLeaseGate(authority_generation=self.authority.generation,
                                          boot_id=self.boot_id, clock=self.clock)
            return result
