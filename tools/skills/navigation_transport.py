"""Production identity boundary around an existing ROS action client.

No ROS imports, threads, publishers or task submission entry points. The owning
executor supplies the UUID type/parser and retains all existing stop/gate checks.
A terminal ledger entry proves neither wheel stopping nor authority transfer.
"""
import threading

from framework.errors import TaskError
from skills.navigation_goal import NavigationGoalLedger, GoalBusy


def _invalid(reason, message):
    return TaskError('CANCEL_FAILED', reason, message, 'safety')


class _MappedFuture:
    """Map only consumed results; the original future remains executor-owned."""
    def __init__(self, original, transform):
        if original is None or any(not callable(getattr(original, name, None))
                                   for name in ('done', 'result')):
            raise _invalid('NAVIGATION_FUTURE_INVALID', 'Action returned no usable future')
        self._original, self._transform = original, transform
        self._lock = threading.RLock()
        self._resolved = False
        self._value = None

    def done(self):
        return self._original.done()

    def result(self):
        # rclpy may return None for an incomplete future. Never consume it as
        # an action result or mark this wrapper resolved before completion.
        if not self.done():
            raise _invalid('NAVIGATION_FUTURE_PENDING', 'Action response is still pending')
        with self._lock:
            if not self._resolved:
                self._value = self._transform(self._original.result())
                self._resolved = True
            return self._value

    def cancelled(self):
        return self._original.cancelled()

    def add_done_callback(self, callback):
        return self._original.add_done_callback(lambda _: callback(self))


class NavigationTransport:
    """Single task, exact goal UUIDs, bounded ledger, no automatic retries."""
    def __init__(self, client, *, task_id, make_goal_id, goal_bytes):
        self._client = client
        self._task_id, self._make_goal_id, self._goal_bytes = task_id, make_goal_id, goal_bytes
        self._ledger = NavigationGoalLedger()
        self._lock = threading.RLock()
        self._sequence = 0
        self._closed = False
        self._errors = []

    def wait_for_server(self, *args, **kwargs):
        with self._lock:
            if self._closed:
                raise _invalid('NAVIGATION_TRANSPORT_CLOSED', 'Navigation client is closed')
        return self._client.wait_for_server(*args, **kwargs)

    def server_is_ready(self):
        with self._lock:
            if self._closed:
                raise _invalid('NAVIGATION_TRANSPORT_CLOSED', 'Navigation client is closed')
        return self._client.server_is_ready() is True

    def destroy(self):
        # Releasing client resources is never a goal terminal or stop proof.
        with self._lock:
            if self._closed:
                return
            self._closed = True
            return self._client.destroy()

    def _accept(self, key, goal_id, handle):
        if (handle is None or type(getattr(handle, 'accepted', None)) is not bool
                or self._goal_bytes(getattr(handle, 'goal_id', None)) != goal_id):
            self._ledger.submission_timeout(*key)
            self._error('acceptance_identity_unconfirmed')
            raise _invalid('NAVIGATION_ACCEPTANCE_IDENTITY_INVALID',
                           'Action acceptance is missing, malformed or belongs to another goal')
        if not self._ledger.submission_result(*key, handle.accepted):
            raise _invalid('NAVIGATION_ACCEPTANCE_IDENTITY_INVALID', 'Action acceptance identity no longer matches')
        return _OwnedHandle(self, key, handle)

    def send_goal_async(self, goal):
        with self._lock:
            if self._closed:
                raise _invalid('NAVIGATION_TRANSPORT_CLOSED', 'Navigation client is closed')
            uuid = self._make_goal_id()
            raw = self._goal_bytes(uuid)
            if raw is None:
                raise _invalid('NAVIGATION_UUID_INVALID', 'Generated goal UUID is invalid')
            number = self._sequence + 1
            key = (self._task_id, 'navigate-' + str(number), raw.hex())
            # A previous uncertain submission or active goal cannot be
            # overwritten even if a caller drops its local future/handle.
            try:
                self._ledger.begin(*key)
            except GoalBusy as exc:
                raise _invalid('NAVIGATION_GOAL_UNRESOLVED', str(exc)) from exc
            self._sequence = number
            try:
                original = self._client.send_goal_async(goal, goal_uuid=uuid)
                return _MappedFuture(original, lambda handle: self._accept(key, raw, handle))
            except Exception:
                self._ledger.submission_timeout(*key)
                self._error('submission_unconfirmed')
                raise

    def _error(self, reason):
        # Bounded diagnostics, not a recovery policy or permission to resend.
        with self._lock:
            self._errors = (self._errors + [reason])[-16:]

    def report(self):
        with self._lock:
            return {'schema_version': 1, 'task_id': self._task_id, 'closed': self._closed,
                    'scope': 'task_local_action_identity', 'goal_count': self._sequence,
                    'current': self._ledger.snapshot(), 'errors': list(self._errors),
                    'motion_authorization': False, 'stopped_verified': None,
                    'cross_process_ownership_proven': False}

    def control_observation(self):
        from framework.navigation_observation import from_transport_report
        return from_transport_report(self.report())


class _OwnedHandle:
    def __init__(self, owner, key, original):
        self._owner, self._key, self._original = owner, key, original

    @property
    def accepted(self):
        return self._original.accepted

    @property
    def goal_id(self):
        return self._original.goal_id

    def _check(self):
        row = self._owner._ledger.snapshot()
        if (row is None or row['identity'] != self._key
                or self._owner._goal_bytes(self.goal_id) != bytes.fromhex(self._key[2])):
            raise _invalid('NAVIGATION_HANDLE_IDENTITY_INVALID', 'Owned action handle UUID or invocation changed')

    @property
    def status(self):
        self._check()
        status = self._original.status
        if type(status) is int and status in self._owner._ledger.TERMINAL:
            if not self._owner._ledger.terminal(*self._key, status):
                raise _invalid('NAVIGATION_RESULT_IDENTITY_INVALID', 'Action status conflicts with the owned goal')
        return status

    def get_result_async(self):
        self._check()
        def result(value):
            self._check()
            status = getattr(value, 'status', None)
            if type(status) is not int or status not in self._owner._ledger.TERMINAL:
                raise _invalid('NAVIGATION_RESULT_INVALID', 'Action has no valid terminal result')
            if not self._owner._ledger.terminal(*self._key, status):
                raise _invalid('NAVIGATION_RESULT_IDENTITY_INVALID', 'Action result conflicts with the owned goal')
            return value
        return _MappedFuture(self._original.get_result_async(), result)

    def cancel_goal_async(self):
        self._check()
        # A cancel call after a terminal is allowed to return the underlying
        # response; it cannot reopen the ledger or target a different goal.
        self._owner._ledger.request_cancel(*self._key)
        def cancelled(value):
            self._check()
            expected = bytes.fromhex(self._key[2])
            code = getattr(value, 'return_code', None)
            try:
                matched = (type(code) is int and code == 0 and any(
                    self._owner._goal_bytes(info.goal_id) == expected for info in value.goals_canceling))
            except (AttributeError, TypeError):
                matched = False
            self._owner._ledger.cancel_result(*self._key, matched)
            return value
        return _MappedFuture(self._original.cancel_goal_async(), cancelled)
