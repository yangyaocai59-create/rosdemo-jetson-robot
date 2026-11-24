"""Bounded observations of the existing task-local NavigationGoalLedger.

Only a trusted owning executor projects its actual NavigationTransport report.
This is navigation evidence, never wheel stopping, remote-client exclusion or
authority. The health channel authenticates the owning process separately.
"""
import copy
import re
from framework.authority_protocol import AuthorityError,exact, identifier, integer


STATES = frozenset(('submitting', 'active', 'terminal', 'rejected'))


def validate_navigation(value, task_id):
    exact(value, ('schema_version', 'task_id', 'goal_count', 'goal', 'closed', 'error_count'))
    if type(value['schema_version']) is not int or value['schema_version'] != 1:
        raise ValueError('unsupported navigation observation')
    if value['task_id'] != identifier(task_id): raise ValueError('navigation task changed')
    count = integer(value['goal_count'], 'goal count')
    errors = integer(value['error_count'], 'navigation errors')
    if count > 4096 or errors > 16 or type(value['closed']) is not bool:
        raise ValueError('unbounded navigation observation')
    goal = value['goal']
    if goal is None:
        if count != 0: raise ValueError('issued goal missing from ledger')
        return copy.deepcopy(value)
    exact(goal, ('invocation_id', 'goal_id', 'state', 'accepted', 'submission_uncertain',
                 'cancel_requested', 'cancel_accepted', 'terminal_status'))
    if count == 0 or goal['invocation_id'] != 'navigate-' + str(count):
        raise ValueError('navigation invocation/count mismatch')
    if not isinstance(goal['goal_id'], str) or re.fullmatch('[0-9a-f]{32}', goal['goal_id']) is None:
        raise ValueError('actual navigation UUID required')
    if goal['state'] not in STATES: raise ValueError('unknown navigation state')
    for key in ('accepted', 'submission_uncertain', 'cancel_requested'):
        if type(goal[key]) is not bool: raise ValueError('typed navigation flags required')
    if goal['cancel_accepted'] is not None and type(goal['cancel_accepted']) is not bool:
        raise ValueError('typed cancel acknowledgement required')
    if goal['cancel_accepted'] is not None and not goal['cancel_requested']:
        raise ValueError('cancel acknowledgement without request')
    if goal['accepted'] != (goal['state'] in ('active', 'terminal')):
        raise ValueError('inconsistent navigation acceptance')
    if goal['submission_uncertain'] and goal['state'] != 'submitting':
        raise ValueError('uncertain submission cannot be idle')
    status = goal['terminal_status']
    if goal['state'] == 'terminal':
        if type(status) is not int or status not in (4, 5, 6):
            raise ValueError('actual terminal action status required')
    elif status is not None: raise ValueError('nonterminal action has terminal status')
    return copy.deepcopy(value)


def from_transport_report(report):
    """Project the existing transport, never infer idle from a local handle."""
    if (not isinstance(report, dict) or type(report.get('schema_version')) is not int
            or report['schema_version'] != 1 or report.get('scope') != 'task_local_action_identity'):
        raise ValueError('versioned owning NavigationTransport report required')
    exact(report, ('schema_version','task_id','closed','scope','goal_count','current','errors',
                   'motion_authorization','stopped_verified','cross_process_ownership_proven'))
    if (report['motion_authorization'] is not False or report['stopped_verified'] is not None
            or report['cross_process_ownership_proven'] is not False):
        raise ValueError('navigation observation cannot claim stop or authority')
    errors = report.get('errors')
    if not isinstance(errors, list) or len(errors) > 16: raise ValueError('bounded error list required')
    row = report.get('current')
    goal = None
    if row is not None:
        if not isinstance(row, dict): raise ValueError('structured goal ledger required')
        key = row.get('identity')
        if not isinstance(key, (tuple, list)) or len(key) != 3 or key[0] != report.get('task_id'):
            raise ValueError('actual goal identity missing')
        goal = {name: row.get(name) for name in ('state', 'accepted', 'submission_uncertain',
                'cancel_requested', 'cancel_accepted', 'terminal_status')}
        goal.update(invocation_id=key[1], goal_id=key[2])
    value = dict(schema_version=1, task_id=report.get('task_id'), goal_count=report.get('goal_count'),
                 goal=goal, closed=report.get('closed'), error_count=len(errors))
    return validate_navigation(value, report.get('task_id'))


def navigation_idle(value, task_id):
    value = validate_navigation(value, task_id)
    return (not value['closed'] and value['error_count'] == 0
            and (value['goal'] is None or value['goal']['state'] in ('terminal', 'rejected')))


def execution_phase(phase,ready,navigation,task_id):
    """Effective phase follows the actual ledger, not a lingering handle.

    Terminal Nav2 callbacks may arrive just before the owner clears its local
    handle. Such an interval must hold zero, rather than extending navigation
    authorization using an already-ended goal. Finalization may still report
    unresolved goals, but cannot renew/authorize them.
    """
    value=validate_navigation(navigation,task_id)
    if ready is not True:return phase
    if value['closed'] or value['error_count']:
        raise AuthorityError('EXECUTION_NAVIGATION_LEDGER_UNAVAILABLE')
    idle=navigation_idle(value,task_id)
    if phase in ('NAVIGATING','RETURNING') and idle:return 'OBSERVING'
    if phase in ('READY_PAUSED','ARMING','OBSERVING','CAPTURING') and not idle:
        raise AuthorityError('EXECUTION_HOLD_WITH_UNRESOLVED_GOAL')
    return phase


class NavigationObservationTracker:
    """Reject ledger reset/reuse or skipped unresolved ownership transitions."""
    def __init__(self, task_id):
        self.task_id = identifier(task_id)
        self.latest = None
        self.seen = set()

    def observe(self, value):
        value = validate_navigation(value, self.task_id)
        old = self.latest
        if old is None:
            # Controlled executors must advertise their initial empty ledger
            # before activation. Attaching to an already-issued goal is unsafe.
            if value['goal_count'] != 0: raise ValueError('initial navigation ledger not empty')
        else:
            before, after = old['goal_count'], value['goal_count']
            if after < before or after > before + 1: raise ValueError('navigation ledger sequence changed')
            if old['closed'] and not value['closed']: raise ValueError('closed transport reopened')
            if value['error_count']<old['error_count']:raise ValueError('navigation errors forgotten')
            if after > before:
                if not navigation_idle(old, self.task_id): raise ValueError('previous goal unresolved')
                if value['goal']['goal_id'] in self.seen:
                    raise ValueError('navigation UUID reused')
            elif before:
                a, b = old['goal'], value['goal']
                if (a['goal_id'], a['invocation_id']) != (b['goal_id'], b['invocation_id']):
                    raise ValueError('navigation identity replaced')
                if a['state'] in ('terminal', 'rejected') and b != a:
                    raise ValueError('terminal navigation state replaced')
                if a['state'] == 'active' and b['state'] not in ('active', 'terminal'):
                    raise ValueError('navigation state regressed')
                if a['cancel_requested'] and not b['cancel_requested']:
                    raise ValueError('navigation cancellation forgotten')
                if a['cancel_accepted'] is not None and b['cancel_accepted'] != a['cancel_accepted']:
                    raise ValueError('navigation cancel acknowledgement replaced')
        if value['goal'] is not None:self.seen.add(value['goal']['goal_id'])
        self.latest = value
        return copy.deepcopy(value)
