"""Task-only mapping entry and lifecycle, without ROS nodes or robot devices."""
from pathlib import Path
from types import SimpleNamespace as S
import hashlib
import json
import sys
import pytest
import yaml

PKG=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PKG));sys.path.insert(0,str(PKG.parents[1]/'tools'))
from rosdemo_auto_mapping import managed_executor as managed
from rosdemo_auto_mapping.session_plan import SessionOptions,build_session_plan,publish_session_plan


@pytest.fixture
def prepared(tmp_path):
    folder=tmp_path/'session'
    config=PKG.parent/'rosdemo_exploration/config'
    files=build_session_plan(SessionOptions(real=True,return_to_start=True),folder=folder,
        room_config=yaml.safe_load((PKG/'config/room.yaml').read_text()),
        mapper_config=yaml.safe_load((config/'mapper_exploration.yaml').read_text()),
        nav_config=yaml.safe_load((config/'nav2_exploration.yaml').read_text()))
    publish_session_plan(folder,files)
    return dict(kind='prepared_mapping',session_directory=str(folder),
                session_sha256=hashlib.sha256(files['session.json']).hexdigest(),mapping_session_id='live-slam-1')


def test_session_is_bound_to_parent_digest_and_claim_is_never_reused(prepared):
    metadata,files=managed.load_prepared_session(prepared)
    sender=S(bootstrap=dict(schema_version=2,task_id='task',context_digest='ctx',source_session='source',
                            execution_artifact=prepared))
    managed.claim_execution(sender)
    claim=Path(prepared['session_directory'])/'managed_execution.json'
    before=claim.read_bytes()
    assert json.loads(before)['execution_artifact']==prepared
    with pytest.raises(FileExistsError):managed.claim_execution(sender)
    assert claim.read_bytes()==before
    metadata['bounds'][0]-=1
    (claim.parent/'session.json').write_text(json.dumps(metadata))
    with pytest.raises(ValueError,match='after parent approval'):managed.load_prepared_session(prepared)


@pytest.mark.parametrize('field,value',[('autostart',True),('autostart',0),('starts_paused',False),
    ('real_output',False),('fresh_map',False),('resume_source','old.json'),
    ('resume_stage','return'),('original_start_pose',[0,0,0])])
def test_managed_entry_refuses_autostart_preview_and_resume_even_with_current_hash(prepared,field,value):
    path=Path(prepared['session_directory'])/'session.json'
    data=json.loads(path.read_bytes());data[field]=value;path.write_text(json.dumps(data))
    prepared['session_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='fresh, paused'):managed.load_prepared_session(prepared)


class Mapper:
    def __init__(self):
        self.task_id='task';self._managed_execution=True;self._managed_activated=False
        self.phase='PAUSED';self.ready=True;self.starts=0
        self.navigator=S(control_observation=lambda:{'actual':'ledger'})
    def execution_observation(self,*,activated):
        return dict(phase=('ARMING' if activated else 'READY_PAUSED') if self.ready else 'INITIALIZING',
                    ready=self.ready,navigation=self.navigator.control_observation())
    def begin_start(self):
        assert self._managed_activated
        self.starts+=1;self.phase='STARTING'


class Sender:
    def __init__(self):
        self.bootstrap=dict(schema_version=2,task_id='task',execution_artifact={})
        self.rows=[];self.before_ack=lambda:None
    def report(self,phase,**kwargs):self.rows.append(dict(phase=phase,**kwargs))
    def wait_active(self,*,pump):
        self.before_ack();pump(.02)


def test_no_enable_before_ack_then_one_shot_activation_and_finalization():
    mapper=Mapper();sender=Sender();lifecycle=managed.ManagedMappingLifecycle(mapper,sender)
    def before_ack():assert mapper.starts==0 and not mapper._managed_activated
    sender.before_ack=before_ack
    lifecycle.activate(lambda _:None)
    assert mapper.starts==1 and mapper._managed_activated
    assert sender.rows[-1]['phase']=='ARMING'
    with pytest.raises(RuntimeError,match='one-shot'):lifecycle.activate(lambda _:None)
    lifecycle.finalize();mapper.ready=False;lifecycle.report()
    assert not mapper._managed_activated and sender.rows[-1]['phase']=='FINALIZING'


def test_lost_readiness_while_waiting_for_ack_does_not_enable():
    mapper=Mapper();sender=Sender();lifecycle=managed.ManagedMappingLifecycle(mapper,sender)
    sender.before_ack=lambda:setattr(mapper,'ready',False)
    with pytest.raises(RuntimeError,match='changed before activation'):lifecycle.activate(lambda _:None)
    assert mapper.starts==0 and not mapper._managed_activated


def test_ack_failure_and_start_failure_both_leave_enable_closed():
    mapper=Mapper();sender=Sender();lifecycle=managed.ManagedMappingLifecycle(mapper,sender)
    def fail():raise TimeoutError('parent absent')
    sender.before_ack=fail
    with pytest.raises(TimeoutError):lifecycle.activate(lambda _:None)
    assert mapper.starts==0 and not mapper._managed_activated
    sender.before_ack=lambda:None;mapper.begin_start=fail
    with pytest.raises(TimeoutError):lifecycle.activate(lambda _:None)
    assert not mapper._managed_activated and sender.rows[-1]['phase']=='FINALIZING'


def test_callback_burst_does_not_flood_health_channel():
    mapper=Mapper();sender=Sender();now=[1.]
    lifecycle=managed.ManagedMappingLifecycle(mapper,sender,clock=lambda:now[0])
    for _ in range(100):lifecycle.report()
    assert len(sender.rows)==1
    now[0]+=.051;lifecycle.report();assert len(sender.rows)==2
    mapper.ready=False;lifecycle.report();assert len(sender.rows)==3


@pytest.mark.parametrize('field,value',[('schema_version',1),('task_id','other')])
def test_wrong_parent_identity_cannot_construct_lifecycle(field,value):
    sender=Sender();sender.bootstrap[field]=value
    with pytest.raises(ValueError):managed.ManagedMappingLifecycle(Mapper(),sender)


def test_no_channel_refused_before_ros_init(monkeypatch):
    monkeypatch.delenv('ROSDEMO_EXECUTOR_HEALTH_FD',raising=False)
    with pytest.raises(RuntimeError,match='inherited health'):managed.main()


def test_original_node_public_routes_cannot_bypass_managed_activation():
    from rosdemo_auto_mapping.node import RoomMapper
    mapper=S(_managed_execution=True,_managed_activated=False)
    for callback in (RoomMapper.start,RoomMapper.return_home):
        response=callback(mapper,None,S())
        assert response.success is False
    for callback,args in ((RoomMapper.begin_start,()),(RoomMapper.request_enable,(True,))):
        with pytest.raises(RuntimeError,match='activation required'):callback(mapper,*args)
    called=[]
    mapper.enable=S(service_is_ready=lambda:True,call_async=lambda request:called.append(request.data))
    RoomMapper.request_enable(mapper,False)
    assert called==[False]


def test_legacy_main_refuses_inherited_task_channel(monkeypatch):
    from rosdemo_auto_mapping.node import main
    monkeypatch.setenv('ROSDEMO_EXECUTOR_HEALTH_FD','99999')
    with pytest.raises(RuntimeError,match='room_mapper_managed'):main([])


def test_cleanup_attempts_every_owner_even_after_first_failure():
    calls=[]
    def operation(name,fail=False):
        def call(*args,**kwargs):
            calls.append(name)
            if fail:raise RuntimeError(name)
        return call
    mapper=S(_managed_activated=True,phase='NAVIGATING',stop=operation('stop',True),
        pool=S(shutdown=operation('pool')),navigator=S(destroy=operation('navigator',True)),
        planner=S(destroy=operation('planner')),log=S(close=operation('log')),destroy_node=operation('node'))
    errors=managed.cleanup_mapper(mapper,S(ok=lambda:False))
    assert [str(e) for e in errors]==['stop','navigator']
    assert calls==['stop','pool','navigator','planner','log','node'] and not mapper._managed_activated


def test_task_result_preserves_mapper_evidence_and_does_not_self_certify_cleanup(tmp_path):
    raw=dict(task_id='task',state='DONE',stopped_verified=True,handoff_verified=True,
             saved=True,mapping_complete=True,return_state='SUCCEEDED')
    result=managed.persist_task_result(tmp_path,'task',raw,cleanup_errors=[OSError('fixture cleanup failure')])
    assert json.loads((tmp_path/'result.json').read_text())==result
    assert result['mapping_result']==raw and result['cleanup_errors']
    assert result['stopped_verified'] is True and 'process_cleanup' not in result


def test_mapper_raw_result_kept_separate_from_managed_task_envelope(tmp_path):
    from rosdemo_auto_mapping.node import RoomMapper
    writes=[]
    mapper=S(_managed_execution=True,folder=tmp_path,atomic_json=lambda path,value:writes.append((path,value)))
    value=dict(state='DONE',saved=True)
    RoomMapper.persist_mapping_result(mapper,value)
    assert writes==[(tmp_path/'mapping_result.json',value)] and mapper.final_mapping_result==value
