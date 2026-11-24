import sys
import threading
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from skills.async_runner import SkillRunner
from skills.read_only_adapters import readiness_adapter,observation_adapter,photo_validation_adapter


def request(skill,params):
    return {'schema_version':1,'task_id':'task-a','skill_id':skill,'invocation_id':'inv-a',
            'map_revision':'map-a','deadline':time.monotonic()+2,'typed_parameters':params}


def execute(skill,params,handler):
    runner=SkillRunner({skill:handler});runner.start(request(skill,params));runner.worker.join(2)
    return runner.poll('inv-a')['result']


def test_readiness_is_reported_without_motion():
    result=execute('check_readiness',{'task_type':'find_object'},readiness_adapter(lambda _: {'ready':False}))
    assert result['outcome']=='failed' and result['code']=='NOT_READY'
    assert result['stopped_verified'] is None


def test_expired_candidate_cannot_decide_center_or_capture():
    candidate={'stamp_ns':10_000_000_000,'frame_id':'optical','box_xyxy':[300,100,340,200]}
    camera={'stamp_ns':10_000_000_000,'frame_id':'optical','cx':320,'width':640}
    data={'candidate':candidate,'camera':camera,'confirmed':True,'now_ns':11_000_000_001,
          'attempt':0,'elapsed_s':10,'max_seconds':600}
    result=execute('observe_target',{'target':'bottle','max_seconds':5},observation_adapter(lambda *_:data))
    assert result['evidence']['decision']['decision']=='observe_again'
    assert result['evidence']['decision']['confirmed'] is False


def test_photo_failure_keeps_structured_reason_through_async_runner():
    stamp=10_000_000_000
    metadata={'position_status':'estimated','source_stamp_ns':stamp,'detections':{
        'status':'ok','stamp_ns':stamp,'objects':[{'label':'bottle','confidence':.5,
        'depth_z_m':1.,'box_xyxy':[100,100,200,200]}]}}
    provider=lambda _: {'metadata':metadata,'target':'bottle','now_ns':stamp+5_000_000_001}
    outcome=execute('capture_evidence',{'observation_id':'view-a'},photo_validation_adapter(provider))
    assert outcome['outcome']=='failed' and outcome['code']=='CAPTURE_FAILED'
    assert outcome['reason']=='PHOTO_STALE' and outcome['evidence']['error_detail']['module']=='capture'
    assert outcome['stopped_verified'] is None
