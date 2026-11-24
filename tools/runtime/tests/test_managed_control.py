"""Original real Manager/inherited health with explicit fake device ports."""
from pathlib import Path
import sys
from types import SimpleNamespace as S
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tasks.tests.test_managed_task_control import fixture,wait,close
from runtime.managed_control import RuntimeManagedControl
from framework.authority_protocol import AuthorityError


class Source:
    def __init__(self,node,attestation,binding,*,stop_event,**options):
        self.receipt=binding;self.stop=stop_event;self.router=None
        self.cleanup=True
    def wait_ready(self):return None
    def ready(self,binding):return binding==self.receipt and not self.stop.is_set()
    def source_endpoints(self,binding):return dict(raw_endpoint='fixture-raw',guarded_endpoint='fixture-guard')
    def bind(self,binding,router):self.router=router
    def producer_zero(self,binding):return True
    def snapshot(self):return dict(cleanup_complete=self.stop.is_set() and self.cleanup,owned_group_gone=self.stop.is_set() and self.cleanup)


def build_fixture(tmp_path,monkeypatch):
    a,old,m,phase,ack,cancelled,sources,routers=fixture(tmp_path,monkeypatch)
    observations=S(inputs=old.inputs_supplier,output=old.output_supplier,
        wheel_stop=lambda since:dict(stopped_verified=True,samples=[]),snapshot=lambda:dict(scope='fake_device_ports'))
    c=RuntimeManagedControl(a,node=None,observations=observations,context_supplier=old.context_supplier,
        tap_attestation={},handoff_supplier=lambda task,since:dict(task_id=task,process_group_gone=True),
        source_factory=Source)
    m.execution_guard=c;c.attach_manager(m)
    return a,c,m,phase,ack


def test_original_manager_is_attached_once_and_actual_inherited_health_activates(tmp_path,monkeypatch):
    a,c,m,phase,ack=build_fixture(tmp_path,monkeypatch)
    try:
        task=m.start(dict(task='find_bottle',allow_motion=True,request_id='runtime-original-manager'))['id']
        wait(lambda:ack.exists())
        assert m.execution_guard is c and c.manager is m and a.snapshot()['state']=='ACTIVE'
        assert c.source.router is c.phase_source and c.last_execution['navigation']['goal_count']==0
        assert c.snapshot()['runtime_manager_attached'] is True
        with pytest.raises(AuthorityError,match='ALREADY_ATTACHED'):c.attach_manager(m)
        c.revoke(task);assert a.snapshot()['state']=='DRAINING' and c.source.stop.is_set()
    finally:close(m,c)


def test_source_cleanup_cannot_be_replaced_by_executor_handoff_claim(tmp_path,monkeypatch):
    a,c,m,phase,ack=build_fixture(tmp_path,monkeypatch)
    try:
        task=m.start(dict(task='find_bottle',allow_motion=True,request_id='runtime-owned-cleanup'))['id']
        wait(lambda:ack.exists());c.revoke(task);c.source.cleanup=False
        assert c._handoff(task,0.) is None
        c.source.cleanup=True
        assert c._handoff(task,0.)['task_id']==task
    finally:close(m,c)


def test_no_new_mapping_context_is_invented_to_reserve_a_lease(tmp_path,monkeypatch):
    a,c,m,phase,ack=build_fixture(tmp_path,monkeypatch)
    try:
        with pytest.raises(AuthorityError,match='MAPPING_PREPARATION_NOT_IMPLEMENTED'):
            c.prepare('task',dict(task='map_room',request_id='fresh-map-test'),dict(ready=True))
        assert a.snapshot()['state']=='IDLE' and c.source is None and not ack.exists()
    finally:close(m,c)
