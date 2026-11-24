"""Non-production adapter for saving one already-confirmed two-frame image.

This module owns no ROS client or motion authority and is not registered with
the deployed task manager. The trusted coordinator must cancel its own goal,
verify actual stopping, bind a current task/map/sensor generation, and supply
an independently validated writer. This adapter cannot prove any of those facts
by itself. A successful receipt is not permission to navigate or return.
"""
from dataclasses import dataclass
import math
import threading
import time

from framework.schema_v1 import validate_skill_request
from skills.two_frame_evidence import TwoFrameEvidenceSession


@dataclass(frozen=True)
class VerifiedWrite:
    """Receipt issued only by a trusted writer after its own file checks."""
    artifact_id: str
    source_stamp_ns: int
    verified: bool


def _result(request, outcome, code, evidence=None):
    return {'schema_version': 1, 'task_id': request['task_id'],
            'skill_id': request['skill_id'], 'invocation_id': request['invocation_id'],
            'outcome': outcome, 'code': code, 'reason': None,
            'evidence': evidence or {}, 'artifacts': [],
            'returned': None, 'stopped_verified': None}


class LockedEvidenceAdapter:
    """Single-use SkillRunner handler with cooperative cancellation.

    `is_current(identity)` must validate coordinator-owned task, map, camera
    session and runtime generation. `is_stopped(identity)` must independently
    validate fresh wheel feedback AND the safety gate; a bool supplied by an
    untrusted caller is not evidence. Both callbacks are invoked before and
    after writing. The coordinator must invalidate the context on transitions.

    `writer(confirmation, frame, cancel)` receives the pinned image, not a new
    camera observation. It is trusted to verify the artifact and return a
    VerifiedWrite. The adapter cannot force a blocking writer to terminate:
    cancellation is cooperative and the skill remains active until it returns.
    A timeout/cancel during writing can leave an orphan artifact; it is never
    returned as task success. A caller must serialize terminal publication
    against external cancellation/context changes; a returned result alone
    cannot make an external coordinator transaction atomic.
    """
    def __init__(self, session, observation_id, *, is_current, is_stopped, writer,
                 clock=time.monotonic):
        if not isinstance(session, TwoFrameEvidenceSession):
            raise TypeError('task-scoped two-frame session required')
        if not isinstance(observation_id, str) or not observation_id.strip():
            raise ValueError('observation ID required')
        if not all(callable(x) for x in (is_current, is_stopped, writer, clock)):
            raise TypeError('trusted injected callbacks required')
        self._session = session
        self._observation_id = observation_id
        self._identity = {'task_id': session.task_id, 'map_revision': session.map_revision,
                          'sensor_session_id': session.sensor_session_id,
                          'runtime_generation': session.runtime_generation}
        self._is_current, self._is_stopped = is_current, is_stopped
        self._writer, self._clock = writer, clock
        self._lock, self._started = threading.Lock(), False

    def __call__(self, request, cancel):
        validate_skill_request(request)
        if request['skill_id'] != 'capture_evidence':
            raise ValueError('capture_evidence skill required')
        if (request['task_id'] != self._identity['task_id'] or
                request['map_revision'] != self._identity['map_revision'] or
                request['typed_parameters']['observation_id'] != self._observation_id):
            raise ValueError('evidence identity mismatch')
        if not isinstance(cancel, threading.Event):
            raise TypeError('cancellation event required')
        with self._lock:
            if self._started:
                raise RuntimeError('evidence invocation already started')
            self._started = True

        def cancelled():
            now = self._clock()
            return cancel.is_set() or not math.isfinite(now) or now >= request['deadline']

        def current_and_stopped():
            # Only literal True is accepted; exceptions do not grant permission.
            return (self._is_current(dict(self._identity)) is True and
                    self._is_stopped(dict(self._identity)) is True)

        try:
            if cancelled():
                return _result(request, 'cancelled', 'CANCELLED')
            if not current_and_stopped():
                return _result(request, 'failed', 'CONTEXT_OR_STOP_UNCONFIRMED')
            if cancelled():
                return _result(request, 'cancelled', 'CANCELLED')
            confirmation, frame = self._session.claim(**self._identity)
            if cancelled():
                return _result(request, 'cancelled', 'CANCELLED')
            receipt = self._writer(confirmation, frame, cancel)
            if cancelled():
                return _result(request, 'interrupted', 'WRITE_OUTCOME_DISCARDED')
            if not current_and_stopped():
                return _result(request, 'failed', 'CONTEXT_OR_STOP_UNCONFIRMED')
            if cancelled():
                return _result(request, 'interrupted', 'WRITE_OUTCOME_DISCARDED')
            if (not isinstance(receipt, VerifiedWrite) or receipt.verified is not True or
                    not isinstance(receipt.artifact_id, str) or not receipt.artifact_id.strip() or
                    type(receipt.source_stamp_ns) is not int or receipt.source_stamp_ns != frame.stamp_ns):
                return _result(request, 'failed', 'WRITE_RECEIPT_INVALID')
            return _result(request, 'succeeded', 'EVIDENCE_SAVED',
                           {'observation_id': self._observation_id,
                            'source_stamp_ns': frame.stamp_ns,
                            'artifact_id': receipt.artifact_id,
                            'photo_validated_by_trusted_writer': True})
        finally:
            self._session.close()
