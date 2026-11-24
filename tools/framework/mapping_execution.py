"""Project the existing RoomMapper state and actual task-local goal ledger.

No heartbeats, ROS clients, authority, freshness refresh or process ownership.
The owning executor must separately obtain activation through the inherited
health channel; this projection alone never enables a mapper or a controller.
"""
from framework.authority_protocol import AuthorityError
from framework.navigation_observation import validate_navigation, navigation_idle, execution_phase
from framework.authority_protocol import exact, identifier
import os
import re


def mapping_execution_artifact(value):
    """A trusted parent's fixed prepared-session binding, not an HTTP input.

    Sent over the inherited bootstrap socket. The file digest binds the whole
    manifest (which itself names/digests its four inputs). It does not prove a
    live SLAM owner: Runtime must independently retain/verify that owner.
    """
    exact(value, ('kind', 'session_directory', 'session_sha256', 'mapping_session_id'))
    if value['kind'] != 'prepared_mapping':
        raise ValueError('prepared mapping artifact required')
    folder = value['session_directory']
    if (not isinstance(folder, str) or not os.path.isabs(folder) or '\0' in folder
            or len(folder) > 4096 or os.path.normpath(folder) != folder or folder == '/'):
        raise ValueError('fixed absolute mapping session directory required')
    if not isinstance(value['session_sha256'], str) or re.fullmatch('[0-9a-f]{64}', value['session_sha256']) is None:
        raise ValueError('mapping session manifest SHA256 required')
    identifier(value['mapping_session_id'], 'prepared mapping session')
    return dict(value)

MAPPING_PHASES = frozenset(('PAUSED', 'WAITING_INPUTS', 'STARTING', 'ARMING',
    'EXPLORING', 'PLANNING', 'NAVIGATING', 'RETURN_PLANNING', 'RETURNING',
    'RETURN_VERIFY', 'STOPPING', 'SAVING', 'DONE', 'PARTIAL', 'FAULT'))


def mapping_execution_observation(phase, *, task_id, navigation, ready, activated,
                                  after_save='final', stop_cause=None):
    if phase not in MAPPING_PHASES or type(ready) is not bool or type(activated) is not bool:
        raise ValueError('typed mapping phase and lifecycle observations required')
    if after_save not in ('final', 'resume', 'return'):
        raise ValueError('explicit mapping continuation required')
    navigation = validate_navigation(navigation, task_id)
    final = (phase in ('DONE', 'PARTIAL', 'FAULT')
             or phase in ('STOPPING', 'SAVING') and (after_save == 'final' or stop_cause == 'FAULT')
             or phase == 'PAUSED' and activated)
    if final:
        return dict(phase='FINALIZING', ready=False, navigation=navigation)
    if navigation['closed'] or navigation['error_count']:
        raise AuthorityError('MAPPING_EXECUTION_LEDGER_UNAVAILABLE')
    idle = navigation_idle(navigation, task_id)
    if not activated:
        if phase != 'PAUSED' or navigation['goal_count'] != 0:
            raise AuthorityError('MAPPING_EXECUTION_NOT_INITIAL_PAUSE')
        return dict(phase='READY_PAUSED' if ready else 'INITIALIZING', ready=ready, navigation=navigation)
    if not ready:
        raise AuthorityError('MAPPING_EXECUTION_INPUTS_UNAVAILABLE')
    if phase == 'WAITING_INPUTS':
        raise AuthorityError('MAPPING_EXECUTION_AUTOSTART_FORBIDDEN')
    if phase == 'STOPPING':
        # Keep the task alive for a checkpoint/return, but force output zero
        # while pending submit/cancel/result futures resolve. Never report idle
        # merely because the UI has cleared its local goal handle.
        health_phase = 'QUIESCING'
    elif phase == 'SAVING':
        if not idle:
            raise AuthorityError('MAPPING_SAVE_WITH_UNRESOLVED_GOAL')
        health_phase = 'OBSERVING'
    elif phase in ('STARTING', 'ARMING'):
        health_phase = 'ARMING'
    elif not idle:
        health_phase = 'RETURNING' if phase.startswith('RETURN') else 'NAVIGATING'
    else:
        health_phase = 'OBSERVING'
    health_phase = execution_phase(health_phase, True, navigation, task_id)
    return dict(phase=health_phase, ready=True, navigation=navigation)
