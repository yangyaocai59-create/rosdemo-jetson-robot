"""Isolated two-frame evidence coordination; no ROS or motion authority.

Only trusted code may supply the ledger, callbacks and session identities.
An emitted cancel intent is neither an action-client acknowledgement nor
proof of a stationary vehicle. This candidate is not registered in production.
"""
import threading

from skills.locked_evidence_adapter import LockedEvidenceAdapter
from skills.navigation_goal import NavigationGoalLedger


class EvidenceAfterNavigation:
    """Await the *same* goal's terminal event before claiming visual evidence.

    The trusted caller sends the returned cancel intent and delivers the real
    action result to the ledger.  It must independently stop the robot and
    supply fresh wheel/gate checks. A cancelled task cannot authorize a write.
    This object does not prove control ownership or serialize terminal task
    publication with external cancellation; the future coordinator must do so.
    """

    def __init__(self, ledger, session, observation_id, *, invocation_id, goal_id,
                 is_current, is_stopped, writer):
        if not isinstance(ledger, NavigationGoalLedger):
            raise TypeError('trusted navigation ledger required')
        if not all(isinstance(x, str) and x.strip() for x in (invocation_id, goal_id)):
            raise ValueError('goal identity required')
        self._identity = (session.task_id, invocation_id, goal_id)
        self._session = session
        self._session_identity = {'task_id': session.task_id, 'map_revision': session.map_revision,
                                  'sensor_session_id': session.sensor_session_id,
                                  'runtime_generation': session.runtime_generation}
        self._ledger = ledger
        self._adapter = LockedEvidenceAdapter(session, observation_id,
                                              is_current=is_current,
                                              is_stopped=is_stopped, writer=writer)
        self._lock = threading.Lock()
        self._stage = 'new'
        self._cancel_needed = False

    def confirmed(self, cancel):
        """Register a candidate and return an exact-goal cancellation intent.

        Issuing the intent does not confirm that the goal was accepted for
        cancellation, reached terminal state, or that the wheels stopped.
        """
        if not isinstance(cancel, threading.Event):
            raise TypeError('cancellation event required')
        with self._lock:
            if self._stage != 'new':
                raise RuntimeError('candidate already handled')
            if cancel.is_set():
                raise RuntimeError('task cancelled')
            if not self._session.has_confirmation(**self._session_identity):
                raise RuntimeError('two-frame confirmation required')
            row = self._ledger.snapshot()
            if (row is None or row['identity'] != self._identity or
                    row['state'] not in ('active', 'terminal') or row['accepted'] is not True):
                raise RuntimeError('matching accepted goal required')
            action = 'navigation_already_terminal'
            if row['state'] == 'active':
                if self._ledger.request_cancel(*self._identity):
                    self._cancel_needed = True
                    action = 'cancel_exact_goal'
                else:
                    # The goal can finish between snapshot and request_cancel.
                    row = self._ledger.snapshot()
                    if (row is None or row['identity'] != self._identity or
                            row['state'] != 'terminal' or row['accepted'] is not True):
                        raise RuntimeError('cannot request cancellation for goal')
            self._stage = 'await_terminal'
            return {'action': action, 'task_id': self._identity[0],
                    'invocation_id': self._identity[1], 'goal_id': self._identity[2]}

    def capture(self, request, cancel):
        """Consume one pinned frame after exact-goal terminal and stop checks.

        If the action server reports cancel acceptance but not a terminal
        result, no capture is allowed. A success result racing with cancellation
        is terminal too; it does not turn the parent task into success.
        """
        if not isinstance(cancel, threading.Event):
            raise TypeError('cancellation event required')
        with self._lock:
            if self._stage != 'await_terminal':
                raise RuntimeError('confirmation missing or capture already claimed')
            if cancel.is_set():
                raise RuntimeError('task cancelled')
            row = self._ledger.snapshot()
            if (row is None or row['identity'] != self._identity or
                    row['accepted'] is not True or
                    (self._cancel_needed and row['cancel_requested'] is not True) or
                    row['state'] != 'terminal'):
                raise RuntimeError('matching navigation terminal not confirmed')
            self._stage = 'capture_claimed'
        # The adapter independently checks identity, stop, deadline and cancel
        # before and after the trusted writer. It owns release of the session.
        return self._adapter(request, cancel)

    def close(self):
        """Release pins when abandoned; does not cancel a running writer."""
        with self._lock:
            self._stage = 'closed'
        self._session.close()
