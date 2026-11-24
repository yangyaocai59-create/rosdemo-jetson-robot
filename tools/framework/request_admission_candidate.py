"""Offline admission/revoke coordinator; not connected to robot or HTTP.

A caller must already be authenticated. This model uses one in-process
coordinator; a production adapter must first establish exclusive service
ownership across processes and atomically bind Manager's token and request
identity. The journal governs admission, not wheel motion or stop proof.
"""
from dataclasses import dataclass
from threading import Event, RLock

from framework.request_tombstone_candidate import AuthenticatedCaller, _keys


class AdmissionUnavailable(RuntimeError):
    """The durable admission outcome is unknown; do not launch a new task."""


@dataclass(frozen=True)
class CancelOutcome:
    durable_revocation: bool
    cancellation_required: bool
    cancellation_delivery: str  # not_needed, requested, unknown
    stop_confirmed: bool = False


@dataclass(frozen=True)
class ExecutionOutcome:
    """Fake executor reports a verified terminal boundary, not wheel stop."""
    value: object
    terminal_verified: bool


class AdmissionCoordinator:
    """Experimental linearization of journal claims and in-process tokens.

    `execute` must consume the token immediately before every irreversible
    action and provide an independent motion interlock. Registering the token
    is not itself a motion authorization. This coordinator is not a production
    Manager wrapper and does not offer cross-process cancellation.
    """
    def __init__(self, journal, request_cancel):
        self._journal = journal
        self._request_cancel = request_cancel
        self._lock = RLock()
        self._tokens = {}
        self._poisoned = False

    def submit(self, caller, request_id, execute):
        if not isinstance(caller, AuthenticatedCaller):
            raise ValueError('authenticated caller required')
        _keys(caller, request_id)  # reject malformed input without poisoning the service
        with self._lock:
            if self._poisoned:
                raise AdmissionUnavailable('journal failure; maintenance required')
            try:
                admission = self._journal.claim(caller, request_id)
            except Exception as exc:
                self._poisoned = True
                raise AdmissionUnavailable('request admission outcome unknown') from exc
            if admission != 'admitted':
                return {'admission': admission, 'launched': False}
            token = Event()
            self._tokens[(caller, request_id)] = token
        # A concurrent revocation may be recorded before execute begins.
        # The executor must still check the same token at its admission barrier.
        try:
            if token.is_set():
                result = {'admission': 'revoked_before_execute', 'launched': False}
            else:
                outcome = execute(token)
                if not isinstance(outcome, ExecutionOutcome) or outcome.terminal_verified is not True:
                    raise AdmissionUnavailable('executor terminal state unknown')
                result = {'admission': 'admitted', 'result': outcome.value}
            self._journal.mark_finished(caller, request_id)
        except BaseException:
            # The callback may have spawned a child before failing. Keep its
            # binding and durable preparing record; never claim it finished.
            with self._lock:
                self._poisoned = True
            raise
        with self._lock:
            self._tokens.pop((caller, request_id), None)
        return result

    def revoke(self, caller, request_id):
        if not isinstance(caller, AuthenticatedCaller):
            raise ValueError('authenticated caller required')
        _keys(caller, request_id)
        with self._lock:
            token = self._tokens.get((caller, request_id))
            if token is not None:
                token.set()  # fail closed even if persistent storage is broken
            try:
                record = self._journal.revoke(caller, request_id)
            except Exception as exc:
                self._poisoned = True
                failure = exc
                record = None
            else:
                failure = None
        delivery = 'not_needed'
        if token is not None or (record is not None and record['cancel_required']):
            try:
                accepted = self._request_cancel(caller, request_id)
                delivery = 'requested' if accepted is True else 'unknown'
            except Exception:
                delivery = 'unknown'
        if failure is not None:
            raise AdmissionUnavailable('revocation persistence unknown; cancellation requested if possible') from failure
        return CancelOutcome(True, record['cancel_required'], delivery)
