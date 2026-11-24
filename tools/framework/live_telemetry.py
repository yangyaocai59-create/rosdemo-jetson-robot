"""Bounded task-local receive diagnostics; never a readiness or motion grant."""
import math
import time

STREAMS={'state':('/exploration/state',1.6),'scan':('/scan',1.0),'wheels':('/joint_states',.5)}


def number(value):
    if type(value) not in (int,float):return False
    # JSON integers are unbounded; converting an enormous one to a float for
    # isfinite() may raise. A malformed diagnostic must not break /world or
    # task status polling, nor be promoted to a fresh receive observation.
    try:return math.isfinite(value)
    except OverflowError:return False


def capture(task_id,rows,now_elapsed,wall_s,camera_elapsed=None,*,monotonic_s=None):
    monotonic_s=time.monotonic() if monotonic_s is None else monotonic_s
    if not isinstance(task_id,str) or not task_id or not number(now_elapsed) or not number(wall_s) or not number(monotonic_s) or monotonic_s<0:return None
    streams={}
    for key,(topic,_) in STREAMS.items():
        samples=rows.get(topic,[])
        sample=samples[-1] if samples else None
        received=sample.get('elapsed_s') if isinstance(sample,dict) else None
        if number(received) and 0<=received<=now_elapsed:
            streams[key]={'receive_age_s':now_elapsed-received}
    if number(camera_elapsed) and 0<=camera_elapsed<=now_elapsed:
        streams['camera']={'receive_age_s':now_elapsed-camera_elapsed}
    return {'schema_version':1,'task_id':task_id,'observed_unix_s':wall_s,'observed_monotonic_s':monotonic_s,'streams':streams,
            'motion_permission':False}


def accept(data,task_id,stamp,*,now_monotonic=None):
    """Copy only a bounded, task-bound diagnostic payload from progress."""
    now_monotonic=time.monotonic() if now_monotonic is None else now_monotonic
    if (not isinstance(data,dict) or type(data.get('schema_version')) is not int or data['schema_version']!=1
        or data.get('task_id')!=task_id or not isinstance(task_id,str) or not task_id
        or data.get('observed_unix_s')!=stamp or not number(stamp) or data.get('motion_permission') is not False
        or not number(now_monotonic) or not number(data.get('observed_monotonic_s')) or data['observed_monotonic_s']<0
        or not 0<=now_monotonic-data['observed_monotonic_s']<=15
        or not isinstance(data.get('streams'),dict)):return None
    values={}
    for key in (*STREAMS,'camera'):
        if key not in data['streams']:continue
        item=data['streams'][key]
        age=item.get('receive_age_s') if isinstance(item,dict) else None
        if not number(age) or not 0<=age<=86400:return None
        values[key]={'receive_age_s':age}
    return {'schema_version':1,'task_id':task_id,'observed_unix_s':stamp,'observed_monotonic_s':data['observed_monotonic_s'],'streams':values,'motion_permission':False}


def project(current,now):
    """Age task-bound evidence, refusing finished, mismatched or malformed data."""
    if not isinstance(current,dict) or current.get('state') not in ('preparing','mapping','saving','stopping','finalizing','searching','stopping_candidate','observing','capturing','returning','cancelling'):
        return None
    if not isinstance(current.get('id'),str) or not current['id']:return None
    data=current.get('task_live_telemetry')
    if (not isinstance(data,dict) or type(data.get('schema_version')) is not int or data['schema_version']!=1 or data.get('task_id')!=current.get('id')
        or data.get('motion_permission') is not False or not number(now) or not number(data.get('observed_monotonic_s')) or data['observed_monotonic_s']<0):return None
    elapsed=now-data['observed_monotonic_s']
    if not 0<=elapsed<=5 or not isinstance(data.get('streams'),dict):return None
    output={}
    for key,(_,horizon) in {**STREAMS,'camera':('',1.0)}.items():
        value=data['streams'].get(key);age=value.get('receive_age_s') if isinstance(value,dict) else None
        total=age+elapsed if number(age) and age>=0 else None
        output[key]={'receipt_state':'unavailable' if total is None else 'recent' if total<=horizon else 'stale',
                     'receive_age_s':round(total,3) if total is not None else None}
    return {'schema_version':1,'task_id':data['task_id'],'streams':output,
            'source':'active_task_receive_observation','motion_permission':False,
            'note':'任务进程接收状态，不验证源时间、定位精度或停车，不作为运动许可。'}
