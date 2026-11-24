"""Installed-core path checks in isolated Python; no ROS server or robot IO."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import pytest

PACKAGE=Path(__file__).resolve().parents[1]
WORKSPACE=PACKAGE.parents[1]
CORE_FILES=('framework/errors.py','framework/authority_protocol.py',
            'framework/navigation_observation.py','framework/mapping_execution.py','framework/execution_health.py','framework/mapping_result.py',
            'skills/navigation_goal.py','skills/navigation_transport.py')


def test_actual_humble_goal_uuid_bytes_and_invalid_values(monkeypatch):
    from types import SimpleNamespace
    import numpy as np
    from unique_identifier_msgs.msg import UUID
    monkeypatch.syspath_prepend(str(PACKAGE))
    from rosdemo_auto_mapping.node import _goal_bytes
    # Real generated ROS type, but no node, executor or action is started.
    actual=UUID(uuid=list(range(16)))
    assert isinstance(actual.uuid[0],np.uint8)
    assert _goal_bytes(actual)==bytes(range(16))
    for raw in (None,[],[0]*16,[True]*16,[np.bool_(True)]*16,
                [1.0]*16,[-1]*16,[256]*16,[1]*15,[1]*17):
        assert _goal_bytes(SimpleNamespace(uuid=raw)) is None


def core(tmp_path):
    root=tmp_path/'core'
    for name in CORE_FILES:
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(WORKSPACE/'tools'/name,path)
    return root


def run(root,code):
    prefix=('import sys,json;from pathlib import Path\nsys.path.insert(0,'+repr(str(PACKAGE))+')\n'
            'from rosdemo_auto_mapping.navigation_identity import load_navigation_transport_type\n')
    result=subprocess.run([sys.executable,'-I','-B','-c',prefix+code,str(root)],capture_output=True,timeout=5)
    assert result.returncode==0,result.stderr.decode()
    return result.stdout.decode().strip()


def test_shared_transport_tracks_actual_uuid_terminal_and_closed_server(tmp_path):
    root=core(tmp_path)
    result=run(root,'''from types import SimpleNamespace as S
Transport=load_navigation_transport_type(sys.argv[1])
class Future:
 def __init__(self,value):self.value=value
 def done(self):return True
 def result(self):return self.value
 def add_done_callback(self,callback):callback(self)
class Client:
 def server_is_ready(self):return True
 def send_goal_async(self,goal,*,goal_uuid):
  self.received=bytes(goal_uuid.uuid)
  return Future(S(accepted=True,goal_id=goal_uuid,status=2,get_result_async=lambda:Future(S(status=4))))
 def destroy(self):self.closed=True
client=Client();transport=Transport(client,task_id='mapping-test',make_goal_id=lambda:S(uuid=list(range(16))),goal_bytes=lambda value:bytes(value.uuid))
if not transport.server_is_ready():raise RuntimeError('server not ready')
handle=transport.send_goal_async(S()).result();handle.get_result_async().result()
report=transport.report()
if report['current']['terminal_status']!=4 or report['current']['identity'][2]!=client.received.hex():raise RuntimeError('identity/terminal mismatch')
transport.destroy()
try:transport.server_is_ready()
except Exception as exc:
 if exc.detail['reason']!='NAVIGATION_TRANSPORT_CLOSED':raise
else:raise RuntimeError('closed transport accepted query')
print(json.dumps(dict(task_id=report['task_id'],scope=report['scope'],motion_authorization=report['motion_authorization'])))
''')
    assert json.loads(result)==dict(task_id='mapping-test',scope='task_local_action_identity',motion_authorization=False)


@pytest.mark.parametrize('change',['missing','symlink','cached_overlay'])
def test_missing_or_mixed_installed_identity_modules_are_not_silently_adopted(tmp_path,change):
    root=core(tmp_path);target=root/'skills/navigation_goal.py';prelude=''
    if change=='missing':target.unlink()
    elif change=='symlink':
        outside=tmp_path/'outside.py';outside.write_bytes(target.read_bytes());target.unlink();target.symlink_to(outside)
    else:prelude="from types import ModuleType\nold=ModuleType('framework.errors');old.__file__='/unrelated/framework/errors.py';sys.modules['framework.errors']=old\n"
    result=run(root,prelude+'''try:load_navigation_transport_type(sys.argv[1])
except RuntimeError:print('denied')
else:raise RuntimeError('bad installed core accepted')
''')
    assert result=='denied'


@pytest.mark.parametrize('enabled,stopped,observations,ready_error,expected',[
    (False,True,3,'',True),(True,True,3,'',False),(False,False,3,'',False),
    (False,True,2,'',False),(False,True,3,'stale scan',False)])
def test_room_mapper_initial_observation_uses_actual_paused_inputs(monkeypatch,enabled,stopped,observations,ready_error,expected):
    from types import SimpleNamespace as S
    monkeypatch.syspath_prepend(str(PACKAGE))
    from rosdemo_auto_mapping.node import RoomMapper
    from rosdemo_auto_mapping import navigation_identity
    ledger=object()
    monkeypatch.setattr(navigation_identity,'load_mapping_execution_projector',
                        lambda:lambda phase,**kw:dict(phase=phase,**kw))
    mapper=S(readiness=lambda:ready_error,supervisor={'enabled':enabled},stopped=lambda:stopped,
             map_observations=observations,phase='PAUSED',task_id='mapper',
             navigator=S(control_observation=lambda:ledger))
    result=RoomMapper.execution_observation(mapper,activated=False)
    assert result['ready'] is expected and result['navigation'] is ledger
    assert result['activated'] is False and result['after_save']=='final'
