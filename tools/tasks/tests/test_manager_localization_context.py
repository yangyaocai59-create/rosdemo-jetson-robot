"""Exercise actual Manager handoff with fake executor, no hardware or ROS."""
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from task_manager import Manager, Conflict


def ready():
    return {'ready':True,'loaded_map':{'prefix':'/test/map','mode':'localization','sha256':'a'*64,'disk_bundle':{'source':'disk_artifact_snapshot','algorithm':'sha256_manifest_artifacts_v1','digest':'2df894eda9d9425648b2abb36ef6de34b6fefb1fc597e9c48ed5a46d4ad4eb9b','files':{e:{'sha256':'a'*64} for e in ('.yaml','.pgm','.posegraph','.data')}},
        'publisher_session':{'scope':'observed_dds_publisher_endpoints','invalidated':False,
         'error':None,'expected':{'node':'/slam_toolbox','map_gid':'01'*24,'tf_gid':'02'*24}}}}


class Process:
    pid=123456
    def poll(self):return None
    def send_signal(self,sig):pass


@pytest.fixture
def rig(tmp_path):
    calls=[]
    def spawn(command,**kwargs):calls.append((command,kwargs));return Process()
    m=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'entry.sh',spawn=spawn,
              preflight=lambda _:ready(),require_localization_context=True)
    yield m,calls
    if m.log:m.log.close()
    m.motion_ownership.close_without_release()  # temporary test directory, fake process only


def request(**kw):return dict(task='find_bottle',allow_motion=True,request_id='context-test-123',**kw)


@pytest.mark.parametrize('check',[None,{'ready':True},{'ready':True,'loaded_map':{}}])
def test_required_context_failure_precedes_spawn_and_launch_intent(rig,check):
    m,calls=rig;m.preflight=lambda _:check
    with pytest.raises(Conflict,match='定位会话未确认'):m.start(request())
    assert not calls and m.current is None and not m.requests
    assert not (m.root/'manager.json').exists()
    assert m.motion_ownership.handle is None


def test_fresh_preflight_context_replaces_inherited_values_and_is_persisted(rig,monkeypatch):
    m,calls=rig
    monkeypatch.setenv('ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT','old-context')
    monkeypatch.setenv('ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED','0')
    result=m.start(request());env=calls[0][1]['env']
    context=json.loads(env['ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT'])
    assert context['task_id']==result['id']==env['ROSDEMO_TASK_ID']
    assert context['publisher_session']['map_gid']=='01'*24
    assert env['ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED']=='1'
    persisted=json.loads((m.root/'requests'/(result['id']+'.json')).read_text())
    assert persisted['localization_context']==context
    assert m.start(request())['duplicate'] and len(calls)==1


def test_mapping_does_not_inherit_search_localization_context(rig,monkeypatch):
    m,calls=rig;m.preflight=lambda _:{'ready':True}
    monkeypatch.setenv('ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT','old-context')
    monkeypatch.setenv('ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED','1')
    m.start({'task':'map_room','allow_motion':True,'request_id':'mapping-context-test',
             'new_map_confirmed':True})
    env=calls[0][1]['env']
    assert 'ROSDEMO_EXPECTED_LOCALIZATION_CONTEXT' not in env
    assert 'ROSDEMO_LOCALIZATION_CONTEXT_REQUIRED' not in env


@pytest.mark.parametrize('change',['none','changed','missing'])
def test_recovery_cannot_reuse_old_coordinates_after_map_revision_change(rig,change):
    m,calls=rig
    prior=ready()['loaded_map']
    result={'map_prefix':'/test/map','map_sha256':'a'*64,'disk_map_bundle':prior['disk_bundle'],
            'stopped_verified':True,'returned':False,'home':[0,0,0],'target':'bottle'}
    if change=='missing':result.pop('disk_map_bundle')
    elif change=='changed':result['disk_map_bundle']['digest']='0'*64
    m.current={'id':'prior','task':'find_bottle','state':'finished','result':result}
    payload={'task':'return_home','allow_motion':True,'request_id':'return-context-test',
             'parent_task_id':'prior','recovery_confirmed':True}
    if change=='none':
        m.start(payload)
        assert len(calls)==1 and calls[0][1]['env']['ROSDEMO_SEARCH_OPERATION']=='return_home'
    else:
        with pytest.raises(Conflict,match='旧任务地图完整版本'):m.start(payload)
        assert not calls and m.current['id']=='prior' and m.motion_ownership.handle is None
