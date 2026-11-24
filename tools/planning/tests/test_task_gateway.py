import sys
from pathlib import Path
import threading
import pytest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'tools/tasks'))
from planning.planner import ProposalPlanner
from planning.mock import propose
from planning.task_gateway import ConfirmedTaskGateway
from framework.authority_protocol import AuthorityError
from task_manager import Manager

CTX=dict(service_generation='manager',map_revision='map',capability_revision='capabilities',
         recovery_available=False,recovery_revision=None,supported_targets=['bottle'])


def gateway(submit,query=lambda _:None):
    planner=ProposalPlanner(propose)
    proposal=planner.propose('找瓶子并拍照',lambda:CTX)
    binding={'epoch':'epoch1','release':'release'}
    g=ConfirmedTaskGateway(service_generation='manager',current_context=lambda:CTX,
        readiness_binding=lambda:dict(binding),submit=submit,query_request=query)
    receipt=g.prepare(proposal,fresh_ready=True)
    return g,proposal,receipt,binding


def test_proposal_cannot_execute_until_separate_confirmation():
    calls=[];g,p,r,b=gateway(lambda payload:calls.append(payload))
    with pytest.raises(AuthorityError):g.dispatch(p,r['receipt_id'],'request-1')
    assert not calls
    g.confirm(p,r['receipt_id'])
    g.dispatch(p,r['receipt_id'],'request-1')
    g.dispatch(p,r['receipt_id'],'request-1')
    assert len(calls)==1 and calls[0]['task']=='find_object' and calls[0]['target']=='bottle'


def test_changed_epoch_invalidates_confirmed_proposal_before_submit():
    calls=[];g,p,r,b=gateway(lambda value:calls.append(value))
    g.confirm(p,r['receipt_id']);b['epoch']='epoch2'
    with pytest.raises(AuthorityError):g.dispatch(p,r['receipt_id'],'request-1')
    assert not calls


def test_uncertain_submission_only_queries_original_request_never_resubmits():
    calls=[]
    def submit(payload):calls.append(payload);raise TimeoutError()
    g,p,r,_=gateway(submit,query=lambda request:{'id':'known-task'})
    g.confirm(p,r['receipt_id'])
    assert g.dispatch(p,r['receipt_id'],'request-1')['state']=='SUBMISSION_UNKNOWN'
    assert g.dispatch(p,r['receipt_id'],'request-1')['state']=='SUBMISSION_UNKNOWN'
    assert len(calls)==1
    assert g.reconcile('request-1')['task_id']=='known-task'
    assert len(calls)==1


def test_trusted_gateway_uses_existing_manager_single_task_contract(tmp_path):
    spawned=[]
    class Fake:
        pid=123456789
        def poll(self):return None
        def send_signal(self,sig):pass
    def spawn(*args,**kwargs):spawned.append((args,kwargs));return Fake()
    manager=Manager(tmp_path/'state',tmp_path/'photos',tmp_path/'inert.sh',spawn=spawn)
    try:
        g,p,r,_=gateway(manager.start)
        g.confirm(p,r['receipt_id'])
        accepted=g.dispatch(p,r['receipt_id'],'gateway-request1')
        assert accepted['state']=='ACCEPTED'
        assert g.dispatch(p,r['receipt_id'],'gateway-request1')==accepted
        assert len(spawned)==1 and manager.requests['gateway-request1']==accepted['task_id']
    finally:
        if manager.log:manager.log.close()
        manager.motion_ownership.close_without_release()


def test_provider_cannot_add_authorization_or_shell_fields():
    g,p,r,_=gateway(lambda _:pytest.fail('must not submit'))
    p['plan']['shell']='arbitrary command'
    with pytest.raises(AuthorityError):g.confirm(p,r['receipt_id'])
