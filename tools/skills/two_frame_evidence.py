"""Task-scoped visual-evidence candidate; no ROS clients or motion authority.

This adapter is not connected to the production executor. It deliberately
reuses its two-frame confirmer and accepts the existing bounded RGB buffer by
injection. The caller is responsible for goal cancellation, verifying the
vehicle has stopped, cancellable writing and releasing the session. Returning a
claim is *not* proof of stopping, successful file storage, or navigation safety.
"""
from copy import deepcopy
import inspect
import threading
import weakref

from camera.two_frame_confirmation import TwoFrameConfirmer
from framework.policy import POLICY, effective_search_policy

_buffer_lock = threading.Lock()
_used_buffers = weakref.WeakKeyDictionary()


class TwoFrameEvidenceSession:
    """Confirm a class and retain exact matching source frames for one task.

    All source timestamps passed to the confirmer must be in the camera's
    clock domain. Transfer exclusive ownership of a fresh buffer to this
    session; route frames through receive_frame, never directly to that buffer.
    Buffer identities are single-use even after close. On stream interruption,
    unconfirmed observations are invalidated; an already confirmed and pinned
    snapshot remains claimable for saving, but may not be used as live input.
    New observations require a new sensor session ID, task-start source
    timestamp and fresh buffer. No historical observation or map coordinate
    grants a claim.

    Identity values must originate from the trusted task/runtime coordinator,
    not arbitrary HTTP/model input. Token comparison alone cannot discover an
    external map switch or a process restart. It is the caller's responsibility
    to invalidate this object as soon as any such transition begins.
    """

    def __init__(self, task_id, map_revision, target, task_start_ns, buffer, *,
                 sensor_session_id, runtime_generation, policy=None):
        if not all(isinstance(s, str) and s.strip() for s in
                   (task_id, map_revision, target, sensor_session_id, runtime_generation)):
            raise ValueError('task, map, target, sensor session and runtime generation are required')
        configured = POLICY if policy is None else policy
        effective = effective_search_policy(configured)
        if target not in configured['search']['supported_targets'] or effective.mode != 'two_frame_class':
            raise ValueError('unsupported effective visual policy')
        if any(not callable(getattr(buffer, name, None)) for name in ('receive', 'pin', 'get_pinned', 'release')):
            raise TypeError('task-local evidence buffer required')
        try:
            # Legacy pin(stamps) cannot guarantee which source was retained.
            # Do not silently downgrade or run the operation during probing.
            inspect.signature(buffer.pin).bind((1, 2), expected={})
        except (ValueError, TypeError) as exc:
            raise TypeError('evidence buffer must support pin(stamps, expected=...)') from exc
        self._confirmer = TwoFrameConfirmer(
            target, min_confidence=effective.confirmation_confidence,
            confirmation_window_s=effective.confirmation_window_s,
            max_frame_age_s=effective.max_frame_age_s)
        self._confirmer.reset(task_id, task_start_ns)
        with _buffer_lock:
            try:
                if buffer in _used_buffers:
                    raise ValueError('evidence buffer already belongs to a session')
                _used_buffers[buffer] = True
            except TypeError as exc:
                raise TypeError('evidence buffer must support weak references and hashing') from exc
        self.task_id, self.map_revision, self.target = task_id, map_revision, target
        self.sensor_session_id, self.runtime_generation = sensor_session_id, runtime_generation
        self._buffer = buffer
        self._lock = threading.Lock()
        self._confirmation = None
        self._claimed = False
        self._closed = False
        self._interrupted = False

    def _check_identity(self, task_id, map_revision, sensor_session_id, runtime_generation,
                        *, allow_interrupted=False):
        if self._closed:
            raise RuntimeError('session closed')
        if (task_id, map_revision, sensor_session_id, runtime_generation) != (
                self.task_id, self.map_revision, self.sensor_session_id, self.runtime_generation):
            raise ValueError('task, map or session identity mismatch')
        if self._interrupted and not allow_interrupted:
            raise RuntimeError('stream interrupted')

    def receive_frame(self, message, now_ns, *, task_id, map_revision, sensor_session_id,
                      runtime_generation, motion_state='unknown'):
        """Receive an RGB frame only from the currently bound sensor session."""
        with self._lock:
            self._check_identity(task_id, map_revision, sensor_session_id, runtime_generation)
            return self._buffer.receive(message, now_ns, motion_state=motion_state)

    def update(self, message, now_ns, *, task_id, map_revision, sensor_session_id, runtime_generation):
        """Return True only for the one newly confirmed detection event."""
        with self._lock:
            self._check_identity(task_id, map_revision, sensor_session_id, runtime_generation)
            confirmation = self._confirmer.update(message, now_ns)
            if confirmation is None:
                return False
            stamps = (confirmation.first_stamp_ns, confirmation.second_stamp_ns)
            # Pin before publishing the confirmation to callers. If pinning fails,
            # discard the session instead of advertising unretained evidence.
            try:
                self._buffer.pin(stamps, expected={
                    confirmation.first_stamp_ns: confirmation.first_frame,
                    confirmation.second_stamp_ns: confirmation.second_frame,
                })
            except Exception:
                self._closed = True
                self._buffer.release()
                raise
            self._confirmation = confirmation
            return True

    @property
    def last_reason(self):
        with self._lock:
            return self._confirmer.last_reason

    def has_confirmation(self, *, task_id, map_revision, sensor_session_id, runtime_generation):
        """Check the task-bound pinned confirmation without consuming it."""
        with self._lock:
            self._check_identity(task_id, map_revision, sensor_session_id, runtime_generation,
                                 allow_interrupted=True)
            return self._confirmation is not None and not self._claimed

    def claim(self, task_id, map_revision, *, sensor_session_id, runtime_generation):
        """Claim pinned confirmation and image once, after caller checks safety.

        This is only a revocable reference, not authorization to write or
        report success. The coordinator must check cancellation and current
        generation, verify goal termination and wheel stopping, run a bounded
        cancellable writer, and recheck generation/cancellation before recording
        a result. A writer that published concurrently with cancellation can
        leave an orphan artifact: never report it as a successful task.
        Missing images do not consume the claim: the owner can wait for the
        buffer's bounded late-frame window. A confirmed image never becomes a
        fresh observation merely by being pinned. The existing evidence writer
        performs detailed image/detection and disk-integrity validation.
        """
        with self._lock:
            self._check_identity(task_id, map_revision, sensor_session_id, runtime_generation,
                                 allow_interrupted=True)
            if self._claimed:
                raise RuntimeError('evidence already claimed')
            evidence = self._confirmation
            if evidence is None:
                raise ValueError('target not confirmed')
            frames = ((evidence.second_stamp_ns, evidence.second_frame),
                      (evidence.first_stamp_ns, evidence.first_frame))
            frame = None
            for stamp, metadata in frames:
                candidate = self._buffer.get_pinned((stamp,))
                # The buffer is injected; independently verify the source
                # contract instead of trusting an implementation merely
                # because it accepts an expected keyword.
                if (candidate is not None and isinstance(metadata, dict) and
                        isinstance(metadata.get('frame_id'), str) and metadata['frame_id'].strip() and
                        type(metadata.get('image_width')) is int and type(metadata.get('image_height')) is int and
                        getattr(candidate, 'stamp_ns', None) == stamp and
                        getattr(candidate, 'frame_id', None) == metadata['frame_id'] and
                        getattr(candidate, 'width', None) == metadata['image_width'] and
                        getattr(candidate, 'height', None) == metadata['image_height']):
                    frame = candidate
                    break
            if frame is None:
                raise ValueError('EVIDENCE_IMAGE_MISSING')
            self._claimed = True
            return deepcopy(evidence), frame

    def stream_interrupted(self, *, task_id, map_revision, sensor_session_id, runtime_generation):
        """Stop input; retain an already pinned confirmation solely for saving.

        If the source image had not arrived before interruption, claim fails;
        subsequent frames cannot fill that gap, even if their stamps match.
        """
        with self._lock:
            self._check_identity(task_id, map_revision, sensor_session_id, runtime_generation,
                                 allow_interrupted=True)
            self._confirmer.clear_pending('STREAM_INTERRUPTED')
            self._interrupted = True
            if self._confirmation is None:
                self._closed = True
                self._buffer.release()

    def close(self):
        """Release task-scoped pins on completion, failure or cancellation."""
        with self._lock:
            if not self._closed:
                self._closed = True
                self._confirmation = None
                self._buffer.release()
