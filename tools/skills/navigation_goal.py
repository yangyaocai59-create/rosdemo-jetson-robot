"""Goal identity and terminal-state ledger; no ROS or motion control.

The caller must bind each event to the actual action client's task, invocation
and goal UUID. A terminal result is navigation evidence, never wheel-stop or
ownership-transfer evidence. The production NavigationTransport binds it to the existing task-local client;
it does not grant motion authority or replace independent stop evidence.
"""
import copy
import threading


class GoalBusy(RuntimeError):
    pass


class NavigationGoalLedger:
    TERMINAL = {4: 'succeeded', 5: 'cancelled', 6: 'aborted'}

    def __init__(self):
        self._lock = threading.RLock()
        self._current = None
        self._seen = set()

    @staticmethod
    def _identity(task_id, invocation_id, goal_id):
        values = (task_id, invocation_id, goal_id)
        if any(not isinstance(x, str) or not x or len(x) > 128 for x in values):
            raise ValueError('task, invocation and goal identity must be nonempty strings')
        return values

    def begin(self, task_id, invocation_id, goal_id):
        """Register the actual generated goal UUID before dispatching it."""
        key = self._identity(task_id, invocation_id, goal_id)
        with self._lock:
            if self._current and self._current['state'] not in ('terminal', 'rejected'):
                raise GoalBusy('previous goal has no terminal result')
            # A goal UUID must never be reused, even for a different task.
            if goal_id in self._seen:
                raise ValueError('goal identity already used')
            if len(self._seen) >= 4096:
                raise GoalBusy('goal identity ledger full')
            self._seen.add(goal_id)
            self._current = {'identity': key, 'state': 'submitting',
                             'accepted': False, 'submission_uncertain': False,
                             'cancel_requested': False, 'cancel_accepted': None,
                             'terminal_status': None}
            return self.snapshot()

    def _matches(self, task_id, invocation_id, goal_id):
        key = self._identity(task_id, invocation_id, goal_id)
        return self._current is not None and self._current['identity'] == key

    def submission_timeout(self, task_id, invocation_id, goal_id):
        with self._lock:
            if not self._matches(task_id, invocation_id, goal_id): return False
            row = self._current
            if row['state'] != 'submitting': return False
            row['submission_uncertain'] = True
            return True

    def submission_result(self, task_id, invocation_id, goal_id, accepted):
        if type(accepted) is not bool: raise ValueError('accepted must be boolean')
        with self._lock:
            if not self._matches(task_id, invocation_id, goal_id): return False
            row = self._current
            if row['state'] != 'submitting':
                # Exact duplicate responses are idempotent, never reopen goals.
                return row['accepted'] is accepted and row['state'] != 'rejected' if accepted else row['state'] == 'rejected'
            row['submission_uncertain'] = False
            row['accepted'] = accepted
            row['state'] = 'active' if accepted else 'rejected'
            return True

    def request_cancel(self, task_id, invocation_id, goal_id):
        with self._lock:
            if not self._matches(task_id, invocation_id, goal_id): return False
            row = self._current
            if row['state'] in ('terminal', 'rejected'): return False
            row['cancel_requested'] = True
            return True

    def cancel_result(self, task_id, invocation_id, goal_id, accepted):
        """An acknowledgement, even accepted, is not a terminal result."""
        if type(accepted) is not bool: raise ValueError('accepted must be boolean')
        with self._lock:
            if not self._matches(task_id, invocation_id, goal_id): return False
            row = self._current
            if row['state'] != 'active' or not row['cancel_requested']: return False
            if row['cancel_accepted'] is not None: return row['cancel_accepted'] is accepted
            row['cancel_accepted'] = accepted
            return True

    def terminal(self, task_id, invocation_id, goal_id, status):
        if type(status) is not int or status not in self.TERMINAL:
            raise ValueError('not a terminal action status')
        with self._lock:
            if not self._matches(task_id, invocation_id, goal_id): return False
            row = self._current
            if row['state'] == 'terminal': return row['terminal_status'] == status
            if row['state'] != 'active' or not row['accepted']: return False
            row['state'] = 'terminal'
            row['terminal_status'] = status
            return True

    def snapshot(self):
        with self._lock:
            if self._current is None: return None
            row = copy.deepcopy(self._current)
            if row['state'] in ('terminal', 'rejected'): next_action = 'none'
            elif row['state'] == 'submitting':
                next_action = 'resolve_submission' if row['submission_uncertain'] else 'await_submission'
            elif row['cancel_requested'] and row['cancel_accepted'] is None: next_action = 'cancel_exact_goal'
            else: next_action = 'await_terminal'
            status = row['terminal_status']
            row.update(next_action=next_action,
                       navigation_terminal=row['state'] in ('terminal', 'rejected'),
                       navigation_result=self.TERMINAL.get(status) if status is not None else ('rejected' if row['state'] == 'rejected' else None),
                       # A goal succeeding after cancellation is not permission
                       # to mark the parent task successful or issue a new goal.
                       navigation_succeeded_before_cancel=(status == 4 and not row['cancel_requested']),
                       task_success_proven=False, stopped_verified=None, handoff_clear=False)
            return row
