"""Common mapping task projection; observations never imply process cleanup."""
import copy
import time


def mapping_error(raw,error=None):
    if error:return error
    if raw.get('state')=='FAULT':return raw.get('reason') or raw.get('return_reason') or 'Mapping fault (reason unavailable)'
    if raw.get('return_state')=='FAILED':return raw.get('return_reason') or 'Return failed (reason unavailable)'
    return None


def mapping_cleanup_errors(raw,process_cleanup=None):
    errors=[]
    if raw.get('handoff_verified') is not True:
        errors.append({'step':'mapping_handoff','error':'监督器暂停或导航终态未确认；请保留占用并检查任务记录'})
    if process_cleanup is not None and process_cleanup.get('cleanup_verified') is not True:
        errors.append({'step':'mapping_process_group','error':process_cleanup.get('reason_code') or 'MAPPING_PROCESS_CLEANUP_UNCONFIRMED'})
    return errors


def mapping_status(value):
    phase=value.get('state','WAITING_INPUTS')
    if phase.startswith('RETURN') or value.get('return_state')=='IN_PROGRESS':return 'returning','正在返回本轮建图起点'
    if phase=='SAVING':return 'saving','正在保存地图'
    if phase=='STOPPING':return 'stopping','正在确认停车'
    if phase in ('WAITING_INPUTS','STARTING','ARMING','PAUSED'):return 'preparing','正在检查建图输入和安全条件'
    if phase in ('FAULT','PARTIAL','DONE'):return 'finalizing','正在核对地图、返航和停车结果'
    return 'mapping','正在建图'


def mapping_progress(value,task_id):
    state,message=mapping_status(value)
    return dict(schema_version=1,state=state,message=message,updated_unix_s=time.time(),
        producer='room_mapper_managed',task_id=task_id,evidence_kind='progress_only',stop_verified=False)


def mapping_terminal(raw,*,task_id,session_directory,error=None,cancelled=False,cleanup_errors=()):
    """Same envelope for both executors; actual final group proof belongs to parent."""
    if not isinstance(raw,dict) or type(cancelled) is not bool:raise ValueError('typed mapping result required')
    if raw.get('task_id') not in (None,task_id):raise ValueError('mapping result belongs to another task')
    for key in ('saved','mapping_complete','stopped_verified','handoff_verified'):
        if key in raw and type(raw[key]) is not bool:raise ValueError('typed mapping evidence required')
    error=mapping_error(raw,error)
    errors=mapping_cleanup_errors(raw)+copy.deepcopy(list(cleanup_errors))
    if errors and not error:error='建图运动控制权交接未确认'
    return dict(result_schema_version=1,task='map_room',task_id=task_id,error=error,cancelled=cancelled,
        saved=raw.get('saved',False),mapping_complete=raw.get('mapping_complete',False),
        returned=raw.get('return_state')=='SUCCEEDED',stopped_verified=raw.get('stopped_verified',False),
        session_directory=str(session_directory),map_prefix=(raw.get('last_save') or {}).get('map_prefix'),
        mapping_result=copy.deepcopy(raw),photo=None,cleanup_errors=errors)
