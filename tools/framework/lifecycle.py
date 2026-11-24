"""Independent task/skill/device state vocabulary and conservative projection.

These are read-only projections of existing execution facts, not a controller.
"""
from enum import Enum
from framework.result_contract import capture_confirmation,cleanup_incomplete

class TaskState(str, Enum):
    ACCEPTED='ACCEPTED';PREPARING='PREPARING';RUNNING='RUNNING';RETURNING='RETURNING'
    FINALIZING='FINALIZING';CANCELLING='CANCELLING';INTERRUPTED='INTERRUPTED'
    STOP_UNVERIFIED='STOP_UNVERIFIED';SUCCEEDED='SUCCEEDED';PARTIAL='PARTIAL'
    FAILED='FAILED';CANCELLED='CANCELLED';UNKNOWN='UNKNOWN'

class SkillState(str, Enum):
    ACCEPTED='ACCEPTED';RUNNING='RUNNING';CANCELLING='CANCELLING'
    SUCCEEDED='SUCCEEDED';FAILED='FAILED';CANCELLED='CANCELLED';INTERRUPTED='INTERRUPTED'

class DeviceState(str, Enum):
    UNAVAILABLE='UNAVAILABLE';STARTING='STARTING';READY='READY';DEGRADED='DEGRADED';STOPPED='STOPPED';UNKNOWN='UNKNOWN'

TASK_TRANSITIONS={
 TaskState.ACCEPTED:{TaskState.PREPARING,TaskState.CANCELLING,TaskState.INTERRUPTED},
 TaskState.PREPARING:{TaskState.RUNNING,TaskState.RETURNING,TaskState.FINALIZING,TaskState.CANCELLING,TaskState.INTERRUPTED},
 TaskState.RUNNING:{TaskState.RETURNING,TaskState.FINALIZING,TaskState.CANCELLING,TaskState.INTERRUPTED},
 TaskState.RETURNING:{TaskState.FINALIZING,TaskState.CANCELLING,TaskState.INTERRUPTED},
 TaskState.FINALIZING:{TaskState.SUCCEEDED,TaskState.PARTIAL,TaskState.FAILED,TaskState.CANCELLED,TaskState.STOP_UNVERIFIED,TaskState.INTERRUPTED},
 TaskState.CANCELLING:{TaskState.FINALIZING,TaskState.CANCELLED,TaskState.FAILED,TaskState.STOP_UNVERIFIED,TaskState.INTERRUPTED},
}
SKILL_TRANSITIONS={
 SkillState.ACCEPTED:{SkillState.RUNNING,SkillState.CANCELLING,SkillState.FAILED,SkillState.INTERRUPTED},
 SkillState.RUNNING:{SkillState.CANCELLING,SkillState.SUCCEEDED,SkillState.FAILED,SkillState.CANCELLED,SkillState.INTERRUPTED},
 SkillState.CANCELLING:{SkillState.CANCELLED,SkillState.FAILED,SkillState.INTERRUPTED},
}
DEVICE_TRANSITIONS={
 DeviceState.UNAVAILABLE:{DeviceState.STARTING,DeviceState.STOPPED},
 DeviceState.STARTING:{DeviceState.READY,DeviceState.DEGRADED,DeviceState.UNAVAILABLE,DeviceState.STOPPED},
 DeviceState.READY:{DeviceState.DEGRADED,DeviceState.UNAVAILABLE,DeviceState.STOPPED},
 DeviceState.DEGRADED:{DeviceState.READY,DeviceState.UNAVAILABLE,DeviceState.STOPPED},
 DeviceState.STOPPED:{DeviceState.STARTING,DeviceState.UNAVAILABLE},
 DeviceState.UNKNOWN:{DeviceState.UNAVAILABLE,DeviceState.STARTING,DeviceState.STOPPED},
}

def transition_allowed(kind, previous, following):
    tables={'task':(TaskState,TASK_TRANSITIONS),'skill':(SkillState,SKILL_TRANSITIONS),'device':(DeviceState,DEVICE_TRANSITIONS)}
    if kind not in tables:raise ValueError('未知状态机')
    enum,table=tables[kind]
    try:old,new=enum(previous),enum(following)
    except (TypeError,ValueError) as exc:raise ValueError('未知状态') from exc
    return old==new or new in table.get(old,set())

def stop_ack_required(task):
    """No task or verified stop is safe to release; missing evidence is not stop."""
    if task is None:return False
    if not isinstance(task,dict):return True
    if task.get('state')!='finished':return True
    result=task.get('result') if isinstance(task.get('result'),dict) else {}
    return result.get('stopped_verified') is not True and task.get('operator_stop_ack') is not True

def project_task(task):
    if not isinstance(task,dict):return None
    state=task.get('state');result=task.get('result') if isinstance(task.get('result'),dict) else {}
    if state=='interrupted':stage=TaskState.INTERRUPTED
    elif state=='cancelling':stage=TaskState.CANCELLING
    elif state=='preparing':stage=TaskState.PREPARING
    elif state=='returning':stage=TaskState.RETURNING
    elif state in ('saving','stopping','finalizing'):stage=TaskState.FINALIZING
    elif state in ('searching','mapping','observing','stopping_candidate','capturing'):stage=TaskState.RUNNING
    elif state=='finished':
        if result.get('stopped_verified') is not True:stage=TaskState.STOP_UNVERIFIED
        elif result.get('error'):stage=TaskState.FAILED
        elif cleanup_incomplete(result):stage=TaskState.FAILED
        elif result.get('cancelled') is True:stage=TaskState.CANCELLED
        elif result.get('returned') is not True:stage=TaskState.PARTIAL
        elif task.get('task')=='map_room':
            stage=TaskState.FAILED if result.get('saved') is not True else TaskState.SUCCEEDED if result.get('mapping_complete') is True else TaskState.PARTIAL
        elif task.get('task')=='return_home':stage=TaskState.SUCCEEDED
        elif task.get('task') in ('find_bottle','find_object','resume_search'):
            stage=TaskState.SUCCEEDED if capture_confirmation(result) is True else TaskState.PARTIAL
        else:stage=TaskState.UNKNOWN
    else:stage=TaskState.UNKNOWN
    return {'schema_version':1,'state':stage.value,'legacy_state':state,'automatic_stop_verified':result.get('stopped_verified') is True,
            'operator_stop_ack':task.get('operator_stop_ack') is True,'terminal_process_is_not_stop_proof':True,
            'source':'legacy_task_projection','controls_motion':False}
