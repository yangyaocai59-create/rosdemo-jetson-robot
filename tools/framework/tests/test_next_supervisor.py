import sys
from pathlib import Path
import threading
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.motion_authority import MotionAuthority
from framework.lease_supervisor import LeaseSupervisor
from framework.authority_protocol import AuthorityError


def fixture():
    now=[10.];a=MotionAuthority('robot','boot',clock=lambda:now[0])
    a.reconcile_boot(no_unresolved_owners=True,output_isolated=True,stopped_verified=True)
    ctx=dict(robot_id='robot',boot_id='boot',service_generation='manager',localization_epoch='epoch',release_id='release',policy_digest='policy')
    receipt=a.reserve('task',ctx,readiness_verified=True,source_session='producer')
    a.health(receipt,0,ready=True,context_digest=receipt['context_digest'])
    a.activate(receipt,launch_receipt='launch',producer_quiescent=True)
    sample=dict(schema_version=1,task_id='task',context_digest=receipt['context_digest'],source_session='producer',
                executor_seq=1,received_monotonic_s=now[0],ready=True)
    cancelled=[]
    s=LeaseSupervisor(a,receipt,service_generation='manager',sample_health=lambda:dict(sample),
                      manager_allows=lambda _:True,request_cancel=cancelled.append,clock=lambda:now[0])
    return now,a,s,sample,cancelled


def test_pid_alive_without_new_execution_sample_does_not_renew():
    now,a,s,sample,cancelled=fixture()
    s.tick();assert a.snapshot()['state']=='ACTIVE'
    now[0]+=.1
    with pytest.raises(AuthorityError):s.tick()
    assert a.snapshot()['state']=='DRAINING' and cancelled==['task']


def test_cancel_does_not_wait_for_blocked_health_sampler():
    _,a,s,_,cancelled=fixture();entered=threading.Event();release=threading.Event()
    def sample():entered.set();release.wait(1);raise RuntimeError('fixture end')
    s.sample=sample
    def work():
        try:s.tick()
        except Exception:pass
    thread=threading.Thread(target=work);thread.start()
    try:
        assert entered.wait(1)
        s.close()
        assert a.snapshot()['state']=='DRAINING' and cancelled==['task']
    finally:release.set();thread.join(timeout=1)


def test_context_or_source_mismatch_cancels_without_renewal():
    _,a,s,sample,cancelled=fixture();sample['source_session']='old'
    with pytest.raises(AuthorityError):s.tick()
    assert cancelled==['task'] and a.snapshot()['state']=='DRAINING'


def test_normal_finalization_revokes_without_misclassifying_as_operator_cancel():
    _,a,s,_,cancelled=fixture()
    result=s.begin_finalize()
    assert result['renewal_stopped'] and result['stopped_verified'] is None
    assert not cancelled and a.snapshot()['state']=='DRAINING'


def test_finalization_revoke_failure_keeps_cancellation_fallback():
    _,a,s,_,cancelled=fixture()
    def fail(*a,**k):raise OSError('inert simulated revoke failure')
    a.revoke=fail
    result=s.begin_finalize()
    assert result['error_code']=='AUTHORITY_REVOKE_UNCONFIRMED' and cancelled==['task']


def test_report_received_while_sampling_uses_completion_clock_for_age():
    now,a,s,sample,cancelled=fixture()
    def update():now[0]+=.01;sample['received_monotonic_s']=now[0];return dict(sample)
    s.sample=update;s.tick()
    assert a.snapshot()['state']=='ACTIVE' and not cancelled
