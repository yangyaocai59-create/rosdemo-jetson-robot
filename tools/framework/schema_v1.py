"""Versioned, side-effect-free contracts. Validation does not authorize motion.

``validate_legacy_task_request`` guards the existing HTTP v1 task endpoint.
The richer envelopes below are for integration with future adapters only;
they do not expose an execution endpoint or alter existing task behaviour.
"""
import math,re
from framework.policy import POLICY

TASKS = frozenset(('map_room', 'find_object', 'find_bottle', 'resume_search', 'return_home'))
PHASES = frozenset(('preparing', 'searching', 'mapping', 'returning', 'stopping_candidate',
                    'observing', 'capturing', 'saving', 'stopping', 'finalizing', 'finished'))

def _object(value, required, optional=(), name='object'):
    if not isinstance(value, dict):
        raise ValueError(name+'必须是对象')
    missing = set(required)-value.keys()
    extra = value.keys()-set(required)-set(optional)
    if missing or extra:
        raise ValueError(name+'字段不匹配: missing='+str(sorted(map(str,missing)))+', extra='+str(sorted(map(str,extra))))
    return value

def _version(value, field='schema_version'):
    if type(value) is not int or value != 1:
        raise ValueError('不支持的'+field)

def _text(value, name, limit=128, nullable=False):
    if nullable and value is None:return
    if not isinstance(value, str) or not value.strip() or len(value)>limit or not value.isprintable():
        raise ValueError(name+'必须是非空、有限长度的可打印文本')

def _number(value, name, low=None, high=None, nullable=False):
    if nullable and value is None:return
    try:finite=not isinstance(value,bool) and isinstance(value,(int,float)) and math.isfinite(value)
    except OverflowError:finite=False
    if not finite:
        raise ValueError(name+'必须是有限数值')
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(name+'超出范围')

def _boolean(value,name,nullable=False):
    if nullable and value is None:return
    if type(value) is not bool:raise ValueError(name+'必须是布尔值')

def _vector(value,name,count):
    if not isinstance(value,list) or len(value)!=count:raise ValueError(name+'维度错误')
    for n in value:_number(n,name)

def _json_value(value,name,depth=0):
    """Keep extension evidence JSON-compatible, finite and bounded."""
    if depth>8:raise ValueError(name+'嵌套过深')
    if value is None or type(value) is bool:return
    if isinstance(value,(int,float)):
        _number(value,name);return
    if isinstance(value,str):
        if len(value)>4096:raise ValueError(name+'文本过长')
        return
    if isinstance(value,list):
        if len(value)>100:raise ValueError(name+'列表过长')
        for item in value:_json_value(item,name,depth+1)
        return
    if isinstance(value,dict):
        if len(value)>100:raise ValueError(name+'对象过大')
        for key,item in value.items():
            _text(key,name+'键',128);_json_value(item,name,depth+1)
        return
    raise ValueError(name+'不是JSON值')

def validate_owner_nonce(value):
    # The bridge generates 32 random bytes with secrets.token_urlsafe(32).
    # Shape checks cannot establish entropy; never echo input in errors.
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',value):
        raise ValueError('无效的提交归属凭证')
    return value

def validate_legacy_task_request(payload):
    """Validate existing HTTP payload without accepting planned-v2 features."""
    _object(payload,('task','request_id','allow_motion'),
            ('schema_version','target','mapping','new_map_confirmed','parent_task_id','recovery_confirmed','start_deadline_monotonic_s','owner_nonce'),'task_request')
    if 'schema_version' in payload:_version(payload['schema_version'])
    task=payload['task']
    if not isinstance(task,str) or task not in TASKS:raise ValueError('未知任务')
    if payload['allow_motion'] is not True:raise ValueError('需明确allow_motion=true')
    _text(payload['request_id'],'request_id',100)
    if len(payload['request_id'])<8:raise ValueError('request_id长度须为8至100')
    if 'start_deadline_monotonic_s' in payload:_number(payload['start_deadline_monotonic_s'],'start_deadline_monotonic_s',0)
    if 'owner_nonce' in payload:
        validate_owner_nonce(payload['owner_nonce'])
        if 'start_deadline_monotonic_s' not in payload:raise ValueError('归属绑定提交必须包含启动截止时间')
    target=payload.get('target','bottle')
    if not isinstance(target,str) or target not in POLICY['search']['supported_targets']:
        raise ValueError('不支持的目标')
    if task=='find_bottle' and target!='bottle':raise ValueError('find_bottle只支持bottle')
    if 'new_map_confirmed' in payload:_boolean(payload['new_map_confirmed'],'new_map_confirmed')
    if task=='map_room' and payload.get('new_map_confirmed') is not True:raise ValueError('新建地图需明确确认')
    for key in ('recovery_confirmed',):
        if key in payload:_boolean(payload[key],key)
    if 'parent_task_id' in payload:_text(payload['parent_task_id'],'parent_task_id',128)
    mapping=payload.get('mapping',{})
    _object(mapping,(),('mode','forward','left','right'),'mapping')
    if mapping.get('mode','room') not in ('room','rectangle'):raise ValueError('建图模式无效')
    for name,default in (('forward',6),('left',1),('right',9)):
        value=mapping.get(name,default);_number(value,'mapping.'+name,0,20)
        if name in ('forward','right') and value<=0:raise ValueError(name+'必须大于零')
    return payload

def validate_task_request(value):
    """Proposed structured task request; not wired to execution."""
    required=('schema_version','request_id','source','task_type','map_id','map_revision','bounds',
              'return_policy','completion_requirements','execution_budget','confirmation_context')
    _object(value,required,('target','return_place_id'),'TaskRequest');_version(value['schema_version'])
    _text(value['request_id'],'request_id',100)
    if len(value['request_id'])<8:raise ValueError('request_id过短')
    if value['source'] not in ('web','cli','voice','model'):raise ValueError('未知source')
    if not isinstance(value['task_type'],str) or value['task_type'] not in TASKS:raise ValueError('未知task_type')
    for name in ('map_id','map_revision'):_text(value[name],name,256,nullable=True)
    if value['task_type']!='map_room' and (not value['map_id'] or not value['map_revision']):raise ValueError('需要地图身份和版本')
    if 'target' in value and (not isinstance(value['target'],str) or value['target'] not in POLICY['search']['supported_targets']):raise ValueError('未知目标')
    if value['task_type'] in ('find_object','find_bottle') and 'target' not in value:raise ValueError('寻物需目标类别')
    if value['task_type']=='find_bottle' and value.get('target')!='bottle':raise ValueError('find_bottle只支持bottle')
    b=value['bounds']
    if b is not None:
        _object(b,('frame_id','reference_pose','unit','forward_m','left_m','right_m'),name='bounds')
        _text(b['frame_id'],'frame_id');_vector(b['reference_pose'],'reference_pose',3)
        if b['unit']!='m':raise ValueError('bounds单位必须是m，yaw使用rad')
        for k in ('forward_m','left_m','right_m'):_number(b[k],k,0,20)
        if b['forward_m']<=0 or b['right_m']<=0:raise ValueError('范围必须大于零')
    if value['return_policy'] not in ('task_departure','confirmed_named_place','none'):raise ValueError('未知return_policy')
    if value['return_policy']=='confirmed_named_place':
        _text(value.get('return_place_id'),'return_place_id',256)
    elif 'return_place_id' in value:raise ValueError('当前返航策略不接受return_place_id')
    req=value['completion_requirements']
    _object(req,('target_confirmed','photo','depth','map_position','return','stop'),name='completion_requirements')
    for k,v in req.items():_boolean(v,k)
    budget=value['execution_budget']
    _object(budget,('max_seconds','max_observations','max_replans'),name='execution_budget')
    # Structural bound only. A running task must also pass the active policy.
    _number(budget['max_seconds'],'max_seconds',1,86400)
    for k in ('max_observations','max_replans'):
        if type(budget[k]) is not int or not 0<=budget[k]<=100:raise ValueError(k+'无效')
    c=value['confirmation_context']
    _object(c,('service_instance_id','plan_digest','map_revision','confirmed_unix_s'),name='confirmation_context')
    for k in ('service_instance_id','plan_digest'):_text(c[k],k,256)
    _text(c['map_revision'],'confirmation.map_revision',256,nullable=True)
    if c['map_revision']!=value['map_revision']:raise ValueError('确认地图版本不匹配')
    _number(c['confirmed_unix_s'],'confirmed_unix_s',0)
    return value

def validate_skill_request(value, trusted_internal=False):
    _object(value,('schema_version','task_id','skill_id','invocation_id','map_revision','deadline','typed_parameters'),('motion_owner',),'SkillRequest')
    _version(value['schema_version'])
    for k in ('task_id','skill_id','invocation_id'):_text(value[k],k)
    _text(value['map_revision'],'map_revision',256,nullable=True);_number(value['deadline'],'deadline',0)
    specs={
        'check_readiness':(('task_type',),()),
        'observe_target':(('target','max_seconds'),()),
        'capture_evidence':(('observation_id',),()),
        'navigate_to':(('frame_id','pose'),()),
        'center_target':(('observation_id',),()),
        'return_to_departure':((),()),
        'map_and_explore':(('forward_m','left_m','right_m'),()),
        'stop_and_verify':((),()),
    }
    if value['skill_id'] not in specs:raise ValueError('未知技能')
    required,optional=specs[value['skill_id']]
    params=value['typed_parameters'];_object(params,required,optional,'typed_parameters')
    for k,v in params.items():
        if k=='pose':_vector(v,k,3)
        elif k in ('forward_m','left_m','right_m'):_number(v,k,0,20)
        elif k=='max_seconds':_number(v,k,0.1,86400)
        else:_text(v,k,128)
    if 'target' in params and params['target'] not in POLICY['search']['supported_targets']:raise ValueError('未知目标')
    if 'task_type' in params and params['task_type'] not in TASKS:raise ValueError('未知任务')
    if value['skill_id']=='map_and_explore' and (params['forward_m']<=0 or params['right_m']<=0):raise ValueError('范围必须大于零')
    if 'motion_owner' in value:
        if not trusted_internal:raise ValueError('外部请求不得指定运动所有权')
        _text(value['motion_owner'],'motion_owner')
    return value

def validate_skill_result(value):
    _object(value,('schema_version','task_id','skill_id','invocation_id','outcome','code','reason','evidence','artifacts','returned','stopped_verified'),name='SkillResult')
    _version(value['schema_version'])
    for k in ('task_id','skill_id','invocation_id','code'):_text(value[k],k)
    if value['outcome'] not in ('succeeded','partial','failed','cancelled','interrupted'):raise ValueError('未知outcome')
    _text(value['reason'],'reason',1000,nullable=True)
    if not isinstance(value['evidence'],dict) or not isinstance(value['artifacts'],list):raise ValueError('结果证据格式错误')
    _json_value(value['evidence'],'evidence');_json_value(value['artifacts'],'artifacts')
    for k in ('returned','stopped_verified'):_boolean(value[k],k,nullable=True)
    return value

def validate_observation(value):
    fields=('schema_version','observation_id','task_id','map_revision','device','source_stamp_ns','received_monotonic_s',
            'frame_id','target','score','box_xyxy','depth_m','depth_reason','map_position','position_reason','tf_stamp_ns')
    _object(value,fields,name='Observation');_version(value['schema_version'])
    for k in ('observation_id','task_id','map_revision','device','frame_id','target'):_text(value[k],k,256)
    for k in ('source_stamp_ns','tf_stamp_ns'):
        v=value[k]
        if v is None and k=='tf_stamp_ns':continue
        if type(v) is not int or v<0:raise ValueError(k+'无效')
    _number(value['received_monotonic_s'],'received_monotonic_s',0);_number(value['score'],'score',0,1)
    _vector(value['box_xyxy'],'box_xyxy',4)
    x1,y1,x2,y2=value['box_xyxy']
    if min(x1,y1)<0 or x2<=x1 or y2<=y1:raise ValueError('图像框无效')
    _number(value['depth_m'],'depth_m',0,nullable=True)
    if value['depth_m'] is not None and value['depth_m']<=0:raise ValueError('depth_m必须大于零')
    _text(value['depth_reason'],'depth_reason',256,nullable=True)
    _text(value['position_reason'],'position_reason',256,nullable=True)
    if value['map_position'] is None:
        if value['position_reason'] is None:raise ValueError('无地图坐标需说明原因')
    else:
        _vector(value['map_position'],'map_position',3)
        if value['tf_stamp_ns'] is None:raise ValueError('地图坐标需要TF时间')
    if value['depth_m'] is None and value['depth_reason'] is None:raise ValueError('无深度需说明原因')
    return value

def validate_world_snapshot(value):
    fields=('schema_version','map_id','map_revision','pose_frame_id','measured_pose','pose_age_s','localization_quality',
            'activity_bounds','departure_pose','task_id','sensor_health','observed_unix_s')
    _object(value,fields,name='WorldSnapshot');_version(value['schema_version'])
    for k in ('map_id','map_revision','task_id'):_text(value[k],k,256,nullable=True)
    _text(value['pose_frame_id'],'pose_frame_id',256,nullable=True)
    if (value['map_id'] is None)!=(value['map_revision'] is None):raise ValueError('地图身份和版本须同时提供')
    for k in ('measured_pose','departure_pose'):
        if value[k] is not None:_vector(value[k],k,3)
    _number(value['pose_age_s'],'pose_age_s',0,nullable=True);_number(value['observed_unix_s'],'observed_unix_s',0)
    if value['localization_quality'] not in ('not_evaluated','valid','degraded','unavailable'):raise ValueError('未知定位质量')
    if value['measured_pose'] is not None and value['pose_age_s'] is None:raise ValueError('实测位姿需要年龄')
    if (value['measured_pose'] is not None or value['departure_pose'] is not None) and value['pose_frame_id'] is None:raise ValueError('位姿需要坐标系')
    if value['localization_quality']=='valid' and value['measured_pose'] is None:raise ValueError('无位姿不能声明定位有效')
    if value['activity_bounds'] is not None:
        _vector(value['activity_bounds'],'activity_bounds',4)
        x1,x2,y1,y2=value['activity_bounds']
        if x1>=x2 or y1>=y2:raise ValueError('activity_bounds无效')
    if not isinstance(value['sensor_health'],dict):raise ValueError('sensor_health无效')
    _json_value(value['sensor_health'],'sensor_health')
    return value

def validate_task_event(value):
    _object(value,('schema_version','service_instance_id','task_id','sequence','event_code','phase','source','source_stamp','severity','result_reference'),name='TaskEvent')
    _version(value['schema_version'])
    for k in ('service_instance_id','task_id','phase','result_reference'):_text(value[k],k,256,nullable=True)
    for k in ('event_code','source'):_text(value[k],k,128)
    if type(value['sequence']) is not int or value['sequence']<1:raise ValueError('sequence无效')
    _number(value['source_stamp'],'source_stamp',0)
    if value['severity'] not in ('info','warning','error'):raise ValueError('severity无效')
    return value

def validate_speech_receipt(value):
    fields=('schema_version','announcement_id','event_reference','queued_at','play_started_at','play_finished_at','outcome','device','error_code')
    _object(value,fields,name='SpeechReceipt');_version(value['schema_version'])
    for k in ('announcement_id','event_reference'):_text(value[k],k)
    for k in ('device','error_code'):_text(value[k],k,256,nullable=True)
    _number(value['queued_at'],'queued_at',0)
    for k in ('play_started_at','play_finished_at'):_number(value[k],k,0,nullable=True)
    if value['outcome'] not in ('queued','playing','played','expired','failed','cancelled'):raise ValueError('未知播报结果')
    if value['play_finished_at'] is not None and (value['play_started_at'] is None or value['play_finished_at']<value['play_started_at']):raise ValueError('播报时间顺序无效')
    if value['play_started_at'] is not None and value['play_started_at']<value['queued_at']:raise ValueError('播报开始时间早于入队时间')
    if value['outcome']=='played' and value['play_finished_at'] is None:raise ValueError('播报完成需要结束时间')
    if value['outcome']=='played' and value['error_code'] is not None:raise ValueError('播报成功与错误代码矛盾')
    return value
