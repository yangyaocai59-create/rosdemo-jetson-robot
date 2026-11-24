"""Production two-frame photo skill, using trusted executor callbacks.

No ROS client, detector, motion publisher or task manager is created here.
The caller owns goal cancellation, safety checks, and cleanup of an attached
writer on exceptions. This synchronous skill keeps spinning that caller while
waiting; it is not an independently authorized Action service.
"""
from copy import deepcopy
from dataclasses import dataclass
import threading
import time


@dataclass(frozen=True)
class VisualEvidenceResult:
    photo: dict | None
    warning: str | None


class VisualEvidenceSkill:
    """One task, one attempt using the already pinned confirmation images.

    Failure to save an image returns a warning. Safety, navigation, stop,
    timeout and writer-cleanup failures propagate to the executor's stop path.
    An attempt is consumed even on failure; retries require a new task and new
    evidence. A successful result proves neither return nor physical stopping.
    """
    def __init__(self, *, task_id, target, cache, check_navigation_idle,
                 stop_and_verify, guard, spin, position, make_job, attach_job,
                 terminate_job, record, timeout_error, clock=time.monotonic):
        if not all(isinstance(x, str) and x for x in (task_id, target)):
            raise ValueError('task and target identity required')
        self.task_id, self.target = task_id, target
        self.cache = cache
        self.check_navigation_idle = check_navigation_idle
        self.stop_and_verify, self.guard, self.spin = stop_and_verify, guard, spin
        self.position, self.make_job, self.attach_job = position, make_job, attach_job
        self.terminate_job, self.record = terminate_job, record
        self.timeout_error, self.clock = timeout_error, clock
        self._lock = threading.Lock()
        self._attempted = False

    def run(self, confirmation):
        with self._lock:
            if self._attempted:
                raise RuntimeError('visual evidence attempt already consumed')
            self._attempted = True
        try:
            # Never use a mutable caller-owned detection dictionary after spin.
            evidence = deepcopy(confirmation)
            if (getattr(evidence, 'task_id', None) != self.task_id or
                    getattr(evidence, 'target_class', None) != self.target):
                raise ValueError('visual evidence task or target mismatch')
            self.guard()
            self.check_navigation_idle()
            self.stop_and_verify()
            self.guard()
            stamps = [evidence.second_stamp_ns, evidence.first_stamp_ns]
            deadline = self.clock() + 1.0
            frame = self.cache.get_pinned(stamps[:1])
            while frame is None and self.clock() < deadline:
                self.spin(.05)
                frame = self.cache.get_pinned(stamps[:1])
            if frame is None:
                frame = self.cache.get_pinned(stamps[1:])
            self.guard()
            self.check_navigation_idle()
            if frame is None:
                return self._failed(RuntimeError('EVIDENCE_IMAGE_MISSING'))
            # Optional metric position is computed by the existing adapter;
            # absent depth/TF must not block ordinary two-frame photography.
            mapped, position_reason = self.position(evidence, frame)
            job = None
            try:
                job = self.make_job(evidence, frame, mapped, position_reason)
                try:
                    job.start()
                finally:
                    if job.process is not None:
                        self.attach_job(job)
            except Exception as exc:
                if job is not None and job.process is not None:
                    self.terminate_job(job)  # uncertainty must propagate
                    self.attach_job(None)
                return self._failed(exc)
            while not job.done():
                self.spin(.05)
                if job.enforce_timeout():
                    raise self.timeout_error()
            # Keep the attached job until cleanup is independently verified.
            job.ensure_cleanup()
            self.guard()
            self.check_navigation_idle()
            try:
                photo = job.result()
            except Exception as exc:
                self.attach_job(None)
                return self._failed(exc)
            self.attach_job(None)
            photo = dict(photo, capture_mode='visual_evidence',
                         confirmation_rule='two_distinct_frames')
            self.record('photo_saved', {'saved': photo['saved'],
                                       'source_stamp_ns': photo['source_stamp_ns']})
            return VisualEvidenceResult(photo, None)
        finally:
            self.cache.release()

    def _failed(self, exc):
        warning = '照片保存失败：' + str(exc)
        self.record('photo_save_failed', {'reason': warning})
        return VisualEvidenceResult(None, warning)
