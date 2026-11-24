"""Privacy-bounded projection for the authenticated diagnostic download.

This is an observational summary, never an input to motion readiness.  Values
from processes, ROS messages and task history are treated as untrusted: only
known enum literals, numeric timing data and explicitly named facts leave this
module. Raw errors, task text, paths, poses, headers and images are excluded.
"""
import json
import itertools
import math
import re
import time

MAX_REPORT_BYTES = 65536
MAX_EVENTS = 100
MAX_REQUESTS = 128

TASKS = frozenset({'find_bottle','find_object','map_room','resume_search','return_home','transition','stack_startup','vision_startup','stack_post_vision'})
STATES = frozenset({'preparing','mapping','saving','stopping','finalizing','searching','stopping_candidate','observing','capturing','returning','cancelling','finished','interrupted'})
MODES = frozenset({'standby','maintenance','mapping','localization','search'})
RUNTIME_STATES = frozenset({'standby','services_started','starting','degraded'})
FAILURES = frozenset({'NONE','STOP_UNVERIFIED','BASE_FAULT','CANCELLED','VISION_UNAVAILABLE','LOCALIZATION_OR_MAP','SAFETY_GATE','RETURN_FAILED','CAPTURE_FAILED','TASK_FAILED','NAVIGATION_FAILED','CANCEL_FAILED','HANDOFF_UNCONFIRMED','MAP_SAVE_FAILED','MAP_PARTIAL','RETURN_INCOMPLETE','CAPTURE_UNCONFIRMED','TARGET_NOT_CONFIRMED'})
EVENTS = frozenset({'service_interrupted','launch_failed','task_prepared','task_started','terminal_unconfirmed','recovery_unconfirmed','cancel_delivery_failed','cancel_requested','operator_stop_ack','status_stale','status_recovered','progress','stop_unverified','handoff_unconfirmed','safety_stop','failed','base_fault','save_failed','return_failed','cancel_failed','localization_failed','navigation_failed','camera_unavailable','capture_failed','partial','interrupted','not_found','incomplete','return_pose_unverified','capture_unconfirmed_returned'}) | STATES
ROUTES = frozenset({'/api/v1/status','/api/v1/requests/status','/api/v1/requests/revoke','/api/v1/events','/api/v1/runtime','/api/v1/runtime/check','/api/v1/runtime/mode','/api/v1/preflight','/api/v1/preparation/cancel','/api/v1/tasks','/api/v1/cancel','/api/v1/environment/select-map','/api/v1/environment/use-completed-map','/api/v1/world','/api/v1/world/places','/api/v1/history','/api/v1/photo','/api/v1/task-metrics','/api/v1/announcements','/api/v1/service-diagnostics','/api/v1/diagnostic-report'})
STREAMS = ('state','scan','wheels','camera','battery')
OBS_STATES = frozenset({'recent','stale','unavailable','future_at_check'})
ISSUE_CODES = {
    '定位导航栈未就绪：缺少新鲜安全门控状态，请先启动暂停状态的stack':'GATE_NOT_FRESH',
    '雷达数据未更新：检查USB和雷达驱动':'SCAN_NOT_FRESH',
    '未确认四轮静止：检查底盘反馈或等待停车':'WHEELS_NOT_CONFIRMED_STOPPED',
    '定位TF缺失或过期：先恢复定位并在RViz核对':'TF_NOT_FRESH',
    '相机识别未就绪：先启动vision；无需画面里已有瓶子':'VISION_NOT_READY',
    '任务门控仍启用，请先暂停当前任务':'GATE_NOT_PAUSED',
    '安全门控状态格式无效':'GATE_INVALID',
    '当前不是外部导航真实模式':'UNEXPECTED_NAVIGATION_MODE',
}
_HEX = re.compile(r'\A[0-9a-f]{32}\Z')


def _dict(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    if type(value) not in (int, float):
        return None
    try:
        if not math.isfinite(value) or abs(value) > 10**15:
            return None
    except (OverflowError, ValueError):
        return None
    return value


def _bool(value):
    return value if type(value) is bool else None


def _enum(value, allowed):
    return value if isinstance(value, str) and len(value) <= 128 and value in allowed else None


def _id(value):
    return value if isinstance(value, str) and len(value) == 32 and _HEX.fullmatch(value) else None


def _select_numbers(row, keys):
    row = _dict(row)
    return {key: _number(row.get(key)) for key in keys}


def _runtime(value):
    value = _dict(value)
    components = _dict(value.get('components'))
    return {'mode':_enum(value.get('mode'), MODES),
            'state':_enum(value.get('state'), RUNTIME_STATES),
            'maintenance_required':_bool(value.get('maintenance_required')),
            'error_present':bool(value.get('error')),
            'external_process_count':len(value['external_processes']) if isinstance(value.get('external_processes'),list) else None,
            'components':{name:{'running':_bool(_dict(components.get(name)).get('running')),
                                'exit_code':_number(_dict(components.get(name)).get('exit_code')),
                                'started_unix_s':_number(_dict(components.get(name)).get('started_unix_s'))}
                          for name in ('stack','vision') if isinstance(components.get(name),dict)}}


def _system(value):
    value = _dict(value)
    temps = _dict(value.get('temperature_c'))
    # Do not export arbitrary thermal-zone names.
    valid = [_number(v) for v in itertools.islice(temps.values(),64)]
    valid = [v for v in valid if v is not None]
    result = _select_numbers(value, ('checked_unix_s','memory_available_mib','memory_total_mib','disk_free_gib'))
    result.update(max_temperature_c=max(valid) if valid else None,
                  temperature_zone_count=len(valid),disk_ready=_bool(value.get('disk_ready')))
    return result


def _task(value):
    if not isinstance(value,dict):
        return None
    result = _dict(value.get('result'))
    facts = _dict(result.get('capabilities_result'))
    failure = _dict(result.get('failure'))
    return {'id':_id(value.get('id')),'task':_enum(value.get('task'),TASKS),
            'state':_enum(value.get('state'),STATES),
            'terminal_record_unconfirmed':_bool(value.get('terminal_record_unconfirmed')),
            'recovery_record_unconfirmed':_bool(value.get('recovery_record_unconfirmed')),
            'started_unix_s':_number(value.get('started_unix_s')),
            'finished_unix_s':_number(value.get('finished_unix_s')),
            'cancel_requested':_bool(value.get('cancel_requested')),
            'stopped_verified':_bool(result.get('stopped_verified')),
            'returned':_bool(result.get('returned')),
            'failure_code':_enum(failure.get('code'),FAILURES),
            'facts':{key:_bool(facts.get(key)) for key in ('map_saved','mapping_complete','target_confirmed','depth_available','map_position_confirmed','photo_saved','photo_confirmed','returned','stopped_verified')}}


def _events(value):
    rows = value[-MAX_EVENTS:] if isinstance(value,list) else []
    return [{'sequence':_number(row.get('sequence')),'task_id':_id(row.get('task_id')),
             'code':_enum(row.get('code'),EVENTS),'unix_s':_number(row.get('unix_s'))}
            for row in rows if isinstance(row,dict)]


def _last_check(value):
    if not isinstance(value,dict):
        return None
    receipt = _dict(value.get('receipt_at_gate'))
    rows = {}
    for name in ('state','scan','wheels','camera'):
        item = _dict(receipt.get(name))
        rows[name] = {'receive_age_s':_number(item.get('receive_age_s')),
                      'fresh_limit_s':_number(item.get('fresh_limit_s')),
                      'received':_bool(item.get('received'))}
    issues = value.get('issues')
    # Exact known text maps to stable codes. Never return raw diagnostic text.
    issue_codes = []
    if isinstance(issues,list):
        for item in issues[:64]:
            if not isinstance(item,str) or len(item)>512: continue
            code = ISSUE_CODES.get(item)
            if code is None and item.startswith('安全门控：') and item.endswith('；不会自动清故障'):
                code = 'SAFETY_GATE_ERROR'
            if code and code not in issue_codes: issue_codes.append(code)
    return {'task':_enum(value.get('task'),TASKS),'checked_unix_s':_number(value.get('checked_unix_s')),
            'ready':_bool(value.get('ready')),'issues_count':len(issues) if isinstance(issues,list) else None,
            'issue_codes':issue_codes,
            'tf_error_present':isinstance(value.get('tf_diagnostic'),dict),
            'receipt_at_gate':rows}


def _sensor(value):
    value = _dict(value); streams = _dict(value.get('streams')); result = {}
    for name in STREAMS:
        item = _dict(streams.get(name))
        result[name] = {'receipt_state':_enum(item.get('receipt_state'),OBS_STATES),
                        'source_state':_enum(item.get('source_state'),OBS_STATES),
                        'receive_age_s':_number(item.get('receive_age_s')),
                        'source_age_s':_number(item.get('source_age_s')),
                        'received_hz':_number(item.get('received_hz'))}
    vision = _dict(value.get('vision')); state = _enum(vision.get('state'),OBS_STATES)
    details = _dict(vision.get('streams') if state == 'recent' else vision.get('last_sample'))
    vision_streams = {}
    for name in ('color','depth','result'):
        item = _dict(details.get(name))
        vision_streams[name] = {'receipt_state':_enum(item.get('receipt_state'),OBS_STATES),
                                'receive_age_s':_number(item.get('receive_age_s')),
                                'rate_hz':_number(item.get('rate_hz')),
                                'window_count':_number(item.get('window_count')),
                                'frames_with_detections':_number(item.get('frames_with_detections')),
                                'frames_with_valid_depth':_number(item.get('frames_with_valid_depth'))}
    return {'streams':result,'check_age_s':_number(value.get('check_age_s')),
            'check_recent':_bool(value.get('check_recent')),'clock_valid':_bool(value.get('clock_valid')),
            'vision':{'state':state,'receive_age_s':_number(vision.get('receive_age_s')),
                      'age_is_lower_bound':_bool(vision.get('age_is_lower_bound')),
                      'source_stamp_available':_bool(vision.get('source_stamp_available')),
                      'streams':vision_streams}}


def _service(value):
    value = _dict(value);poll = _dict(value.get('poll'))
    requests = value.get('requests');requests = requests[-MAX_REQUESTS:] if isinstance(requests,list) else []
    output = []
    for item in requests:
        if not isinstance(item,dict):continue
        method = _enum(item.get('method'),frozenset({'GET','POST'}))
        route = _enum(item.get('route'),ROUTES | {'<other>'})
        row = _select_numbers(item, ('started_unix_s','finished_unix_s','duration_s','lock_wait_s','probe_s','status'))
        row.update(id=_id(item.get('id')),method=method,route=route);output.append(row)
    return {'poll':_select_numbers(poll,('last_started_unix_s','last_completed_unix_s','last_duration_s')),
            'poll_error_present':bool(poll.get('last_error_type')),'requests':output}


def build_report(*, runtime, system, sensor_health, current_task, events,
                 last_check, service_timing, created_unix_s=None):
    """Return a JSON-safe report bounded to MAX_REPORT_BYTES using HTTP encoding."""
    timestamp = time.time() if created_unix_s is None else created_unix_s
    report = {'schema_version':1,'created_unix_s':_number(timestamp),
              'runtime':_runtime(runtime),'system':_system(system),
              'sensor_health':_sensor(sensor_health),'current_task':_task(current_task),
              'events':_events(events),'last_check':_last_check(last_check),
              'service_timing':_service(service_timing),'contains_historical_data':True,
              'motion_submitted':False,'content_omitted':True,'truncated':False}
    def size():
        return len(json.dumps(report,ensure_ascii=False,allow_nan=False).encode('utf-8'))
    if size() > MAX_REPORT_BYTES:
        report['service_timing']['requests'] = []
        report['truncated'] = True
    if size() > MAX_REPORT_BYTES:
        report['events'] = []
        report['truncated'] = True
    if size() > MAX_REPORT_BYTES:
        raise ValueError('diagnostic report exceeds output budget')
    return report
