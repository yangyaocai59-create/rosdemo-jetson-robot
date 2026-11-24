"""Bounded single-invocation skill runner; timed-out workers remain quarantined.

Callbacks are trusted adapters. Python threads are cooperative, not killable.
No ROS initialization or default motion capability is supplied here.
"""
from dataclasses import asdict
import threading
import time
from framework.authority_protocol import AuthorityError, digest, number
from skills.contracts import SkillRequest, SkillResult, MOTION_SKILLS


class CancellationToken:
    def __init__(self):
        self.event = threading.Event()
    def cancel(self): self.event.set()
    def is_set(self): return self.event.is_set()
    def check(self):
        if self.is_set(): raise AuthorityError('SKILL_CANCELLED')


class SkillRunner:
    def __init__(self, adapters, *, check_context, authorize_motion=None, clock=time.monotonic, capacity=1024):
        self.adapters = dict(adapters)
        self.check_context = check_context
        self.authorize = authorize_motion
        self.clock = clock
        if type(capacity) is not int or not 1 <= capacity <= 10000:
            raise ValueError('invalid invocation capacity')
        self.capacity = capacity
        self.lock = threading.RLock()
        self.calls = {}
        self.active = None

    def execute(self, request):
        if not isinstance(request, SkillRequest): raise ValueError('typed SkillRequest required')
        # Reject direct dataclass construction bypassing create validation.
        verified = SkillRequest.create(task_id=request.task_id, invocation_id=request.invocation_id,
            skill=request.skill, arguments=request.arguments, context_ref=request.context_ref,
            policy_digest=request.policy_digest, timeout_s=request.timeout_s)
        if request != verified: raise ValueError('noncanonical SkillRequest')
        key = (request.task_id, request.invocation_id)
        fingerprint = digest(asdict(request))
        with self.lock:
            if key in self.calls:
                row = self.calls[key]
                if row['digest'] != fingerprint: raise AuthorityError('INVOCATION_PAYLOAD_CONFLICT')
                return self._result(row)
            if self.active is not None: raise AuthorityError('SKILL_PREVIOUS_CALL_UNRESOLVED')
            if len(self.calls) >= self.capacity: raise AuthorityError('SKILL_CAPACITY_REACHED')
            if request.skill not in self.adapters: raise AuthorityError('SKILL_ADAPTER_UNAVAILABLE')
            self.check_context(request.context_ref)
            if request.skill in MOTION_SKILLS and (self.authorize is None or self.authorize(request) is not True):
                raise AuthorityError('SKILL_MOTION_NOT_AUTHORIZED')
            now = number(self.clock(), 'skill monotonic')
            row = dict(request=request, digest=fingerprint, token=CancellationToken(), done=threading.Event(),
                       started=now,deadline=now+request.timeout_s,wall_deadline=time.monotonic()+request.timeout_s,
                       result=None, detached=False)
            self.calls[key] = row; self.active = key
            thread = threading.Thread(target=self._run, args=(key, row), daemon=True, name='skill-'+request.skill)
            row['thread'] = thread
            thread.start()
        last = now
        while not row['done'].wait(.01):
            try:
                now = number(self.clock(), 'skill monotonic')
                reason = ('SKILL_CLOCK_REGRESSED' if now < last else
                          'SKILL_DEADLINE_EXCEEDED' if now >= row['deadline'] or time.monotonic() >= row['wall_deadline']
                          else 'SKILL_CANCEL_REQUESTED' if row['token'].is_set() else None)
            except (ValueError,TypeError):reason='SKILL_CLOCK_INVALID'
            if reason is not None:
                row['token'].cancel()
                with self.lock:
                    row['detached'] = True
                return self._unknown(row, reason)
            last = now
        with self.lock:
            return self._result(row)

    def _run(self, key, row):
        request = row['request']
        try:
            row['token'].check()
            self.check_context(request.context_ref)
            result = self.adapters[request.skill](request, row['token'])
            if not isinstance(result, SkillResult) or (result.task_id, result.invocation_id) != key:
                raise ValueError('skill result identity mismatch')
            self.check_context(request.context_ref)
        except BaseException as exc:
            result = self._unknown(row, exc.code if isinstance(exc, AuthorityError) else 'SKILL_EXECUTION_FAILED')
        with self.lock:
            # Linearize result acceptance with cancel(). A cancellation between
            # the callback's return and this lock must supersede its success.
            try:
                now = number(self.clock(), 'skill monotonic')
                late = not row['started'] <= now < row['deadline'] or time.monotonic() >= row['wall_deadline']
            except (ValueError,TypeError):late=True
            if row['token'].is_set() or late:
                result = self._unknown(row, 'SKILL_LATE_RESULT')
            row['result'] = result
            row['done'].set()
            # A completed callback isn't automatically a completed resource cleanup.
            motion_stopped = request.skill not in MOTION_SKILLS or result.stopped_verified is True
            if result.execution_state == 'TERMINAL' and result.cleanup_verified is True and motion_stopped:
                self.active = None

    def _unknown(self, row, reason):
        req = row['request']
        return SkillResult(req.task_id, req.invocation_id, 'FINALIZING', 'UNKNOWN', reason)

    def _result(self, row):
        return row['result'] or self._unknown(row, 'SKILL_CALL_IN_PROGRESS')

    def cancel(self, task_id, invocation_id):
        with self.lock:
            row = self.calls.get((task_id, invocation_id))
            if row is None: raise AuthorityError('SKILL_INVOCATION_UNKNOWN')
            if row['done'].is_set(): return self._result(row)
            row['token'].cancel()
            return self._unknown(row, 'SKILL_CANCEL_REQUESTED')

    def reconcile(self, task_id, invocation_id, *, cleanup_verified, stopped_verified):
        with self.lock:
            key = (task_id, invocation_id)
            row = self.calls.get(key)
            if row is None or not row['done'].is_set() or cleanup_verified is not True:
                raise AuthorityError('SKILL_CLEANUP_UNVERIFIED')
            if row['request'].skill in MOTION_SKILLS and stopped_verified is not True:
                raise AuthorityError('SKILL_STOP_UNVERIFIED')
            if self.active == key: self.active = None
            # Reconciliation does not turn a timed-out invocation into success.
            return self._result(row)
